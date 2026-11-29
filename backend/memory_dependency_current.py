"""Read-only invalidation of declared Memory evidence, never inferred new dependencies."""
from sqlalchemy import select,literal
from sqlalchemy.orm import aliased
from models import Memory,MemoryEvidence,Message
from models.memory_use_policy import MemoryUseDependency as Edge
from resource_budget import MAX_EVIDENCE_READ_ITEMS,MAX_READ_CONTENT_CHARS,ResourceBudgetExceeded


def checked_rows(db,owner,ids):
    """Follow only existing non-supersession edges, with an explicit bounded closure."""
    ids=set(ids);seen=set(ids);edges=[];frontier=ids
    while frontier:
        found=list(db.scalars(select(Edge).where(Edge.user_id==owner,Edge.child_memory_id.in_(frontier),
            Edge.relation_kind!='SUPERSEDES').limit(MAX_EVIDENCE_READ_ITEMS+1)))
        edges.extend(found)
        if len(edges)>MAX_EVIDENCE_READ_ITEMS:raise ResourceBudgetExceeded()
        frontier={e.parent_memory_id for e in found}-seen;seen|=frontier
        if len(seen)>MAX_EVIDENCE_READ_ITEMS:raise ResourceBudgetExceeded()
    rows={m.id:m for m in db.scalars(select(Memory).where(Memory.user_id==owner,Memory.id.in_(seen)))}
    return rows,edges


def valid_ids(db,owner,values):
    """A corrected source invalidates unknown summaries, but not proven disjoint literal clauses."""
    values=list(values)
    if not values:return set()
    from memory_use_policy_service import _exact_scope,content_hash,digest
    ids={m.id for m in values};parent=aliased(Memory);successor=aliased(Memory)
    source_ids=select(MemoryEvidence.message_id).where(MemoryEvidence.memory_id.in_(ids))
    corrections=select(literal('correction').label('kind'),parent.id.label('memory_id'),MemoryEvidence.message_id.label('reference')).join(MemoryEvidence,MemoryEvidence.memory_id==parent.id)
    corrections=(corrections
        .join(successor,successor.supersedes_memory_id==parent.id).where(parent.user_id==owner,successor.user_id==owner,
            parent.status=='superseded',successor.metadata_['explicit_correction_binding'].as_string().is_not(None),
            MemoryEvidence.message_id.in_(source_ids)))
    dependencies=select(literal('dependency'),Edge.child_memory_id,Edge.parent_memory_id).where(
        Edge.user_id==owner,Edge.child_memory_id.in_(ids),Edge.relation_kind!='SUPERSEDES')
    changes=list(db.execute(corrections.union_all(dependencies).limit(MAX_EVIDENCE_READ_ITEMS+1)))
    if len(changes)>MAX_EVIDENCE_READ_ITEMS:raise ResourceBudgetExceeded()
    if not changes:return ids
    parents={row.id:row for row in db.scalars(select(Memory).where(Memory.user_id==owner,
        Memory.id.in_([mid for kind,mid,_ in changes if kind=='correction'])))}
    corrected=[(parents.get(mid),ref) for kind,mid,ref in changes if kind=='correction']
    direct=any(kind=='dependency' for kind,_,_ in changes)
    rows,edges=checked_rows(db,owner,ids) if direct else ({m.id:m for m in values},[])
    evidence=list(db.execute(select(MemoryEvidence.memory_id,Message).join(Message,Message.id==MemoryEvidence.message_id)
        .where(MemoryEvidence.memory_id.in_(rows)).limit(MAX_EVIDENCE_READ_ITEMS+1)))
    if len(evidence)>MAX_EVIDENCE_READ_ITEMS or sum(len(m.content) for _,m in evidence)>MAX_READ_CONTENT_CHARS:raise ResourceBudgetExceeded()
    invalid=set()
    if edges:
        from memory_ownership import owned_memory_evidence
        owned=set(db.scalars(select(Memory.id).where(Memory.id.in_(rows),Memory.user_id==owner,owned_memory_evidence())))
        invalid|=set(rows)-owned
    for mid,source in evidence:
        if source.user_id!=owner or source.role!='user':invalid.add(mid);continue
        for old,sid in corrected:
            if source.id!=sid:continue
            if old is not None and rows[mid].supersedes_memory_id==old.id:
                from memory_service import _memory_record_snapshot
                if (rows[mid].metadata_.get('explicit_correction_binding') and rows[mid].metadata_.get('superseded_target_snapshot')
                        ==_memory_record_snapshot(old)):continue
            left,right=_exact_scope(source,rows[mid]),_exact_scope(source,old) if old is not None else None
            if left is None or right is None or (left[0]<right[1] and right[0]<left[1]):invalid.add(mid)
    # SUPERSEDES means replacement, not derivation from the incorrect proposition.
    explicit_corrected=set(db.scalars(select(Memory.supersedes_memory_id).where(Memory.user_id==owner,
        Memory.supersedes_memory_id.in_(rows),Memory.metadata_['explicit_correction_binding'].as_string().is_not(None)))) if edges else set()
    invalid|={mid for mid,row in rows.items() if row.status=='invalid' or row.deleted_at is not None or mid in explicit_corrected}
    for edge in edges:
        p,c=rows.get(edge.parent_memory_id),rows.get(edge.child_memory_id)
        if (p is None or c is None or content_hash(p.content)!=edge.parent_content_sha256
                or content_hash(c.content)!=edge.child_content_sha256 or edge.provenance_sha256!=digest((str(edge.parent_memory_id),
                    str(edge.child_memory_id),edge.parent_scope_key,edge.child_scope_key))):invalid.add(edge.child_memory_id)
    remaining=set(rows)
    while remaining:
        ready={mid for mid in remaining if not any(e.child_memory_id==mid and e.parent_memory_id in remaining for e in edges)}
        if not ready:invalid|=remaining;break
        remaining-=ready
    changed=True
    while changed:
        before=len(invalid);invalid|={e.child_memory_id for e in edges if e.parent_memory_id in invalid};changed=len(invalid)!=before
    return ids-invalid
