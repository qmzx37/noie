(fixture => {
  const originalSet = Storage.prototype.setItem;
  const seedKey = '__noie_restore_seeded';
  if (localStorage.getItem(seedKey) !== fixture.id) {
    originalSet.call(localStorage, 'noie_auth_session_v1', JSON.stringify({accessToken:'synthetic-browser-only',refreshToken:'synthetic-unused',expiresAt:Math.floor(Date.now()/1000)+3600}));
    originalSet.call(localStorage, fixture.namespace+'_noie_chat_sessions_v1', JSON.stringify([fixture.session,fixture.control]));
    originalSet.call(localStorage, fixture.namespace+'_noie_current_chat_id_v1', fixture.session.id);
    originalSet.call(localStorage, seedKey, fixture.id);
  }
  const observation = window.__NOIE_RESTORE_OBSERVER = {
    installedAt:performance.now(),readyState:document.readyState,mutationCount:0,exposures:[],firstTexts:[],responses:[],storage:[],blockedSockets:[],
    initialSessions:localStorage.getItem(fixture.namespace+'_noie_chat_sessions_v1'),
  };
  const needle=fixture.needle;
  function record(text,kind){
    if(typeof text!=='string'||!text.trim())return;
    if(observation.firstTexts.length<12)observation.firstTexts.push({at:performance.now(),kind,text:text.slice(0,500)});
    const watched=sessionStorage.getItem('__AR_RESTRICTED_NEEDLE')||needle;
    if(watched && text.includes(watched))observation.exposures.push({at:performance.now(),kind,text:text.slice(0,1000)});
  }
  function scan(node,kind){
    if(node.nodeType===Node.TEXT_NODE){if(!node.parentElement?.closest('script,style,head'))record(node.data,kind);return;}
    if(node.nodeType!==Node.ELEMENT_NODE||node.matches('script,style,head'))return;
    const walker=document.createTreeWalker(node,NodeFilter.SHOW_TEXT);
    while(walker.nextNode())if(!walker.currentNode.parentElement?.closest('script,style,head'))record(walker.currentNode.data,kind);
  }
  new MutationObserver(records=>{
    observation.mutationCount+=records.length;
    for(const r of records){
      if(r.target.parentElement?.closest('script,style,head'))continue;
      if(r.type==='characterData'){record(r.oldValue,'oldText');scan(r.target,'changedText');}
      for(const n of r.addedNodes)scan(n,'added');
      for(const n of r.removedNodes)scan(n,'removed');
    }
  }).observe(document,{subtree:true,childList:true,characterData:true,characterDataOldValue:true});
  const fetch=window.fetch.bind(window);
  window.fetch=async(...args)=>{
    const result=await fetch(...args);
    if(String(args[0]).includes('/recommendations/display?'))observation.responses.push({at:performance.now(),status:result.status});
    return result;
  };
  Storage.prototype.setItem=function(key,value){
    if(key===fixture.namespace+'_noie_chat_sessions_v1')observation.storage.push({at:performance.now(),operation:'setItem',valueChanged:this.getItem(key)!==String(value),value:String(value)});
    return originalSet.call(this,key,value);
  };
  const remove=Storage.prototype.removeItem;
  Storage.prototype.removeItem=function(key){if(key===fixture.namespace+'_noie_chat_sessions_v1')observation.storage.push({at:performance.now(),operation:'removeItem',valueChanged:true});return remove.call(this,key);};
  window.WebSocket=function(){observation.blockedSockets.push({at:performance.now(),kind:'WebSocket'});throw Error('TEST_WEBSOCKET_BLOCKED');};
  window.EventSource=function(){observation.blockedSockets.push({at:performance.now(),kind:'EventSource'});throw Error('TEST_EVENTSOURCE_BLOCKED');};
})
