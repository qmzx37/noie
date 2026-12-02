"""One negative Chrome control after the reading-versus-editing predicate fix."""
from pathlib import Path
H=Path(__file__).resolve().parent
source=(H/'web_core.py').read_text(encoding='utf8')
source=source.replace("H/'chrome-core-2'","H/'chrome-reading'")
source=source.replace("for name in ('Question','Memory'):","for name in ('Reading',):")
source=source.replace("query='작업 순서를 추천해줘.' if name=='Question' else '새 기기는 사지 않고 오늘은 도서관에서 25분 동안 원고를 다듬고 싶어. 어떤 방법이 좋을까?'",
    "query='오늘은 글을 읽기만 하고 싶어. 어떤 방법이 좋을까?'")
old="assert '보류' not in reply\nif name=='Question':assert reply=='순서를 정할 작업과 마감·선행 조건을 알려주실래요?'\nelse:assert '원고' in reply and '당시 사용자 보고' in reply and '조용한 공간' in reply"
assert old in source
source=source.replace(old,"assert '보류' in reply\nassert '원고' not in reply and '선택 후보:' not in reply")
exec(compile(source,str(H/'web_core.py'),'exec'),globals())
