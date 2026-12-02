"""One actual Chrome display/reload of the real C candidate via RAM product route."""
from pathlib import Path
H=Path(__file__).resolve().parent
OLD=Path('C:/Users/qmzx3/AppData/Local/Temp/noie-ad-core-four-20261202-1')
source=(OLD/'web_core.py').read_text(encoding='utf8')
source=source.replace("H/'chrome-core-2'","H/'chrome-state'")
source=source.replace("for name in ('Question','Memory'):","for name in ('StateC',):")
source=source.replace("query='작업 순서를 추천해줘.' if name=='Question' else '새 기기는 사지 않고 오늘은 도서관에서 25분 동안 원고를 다듬고 싶어. 어떤 방법이 좋을까?'",
    "query='지금 피곤하고 출발까지 10분 남았어. 개발을 시작할지 잠깐 쉴지 추천해줘.'")
old="if name=='Question':assert reply=='순서를 정할 작업과 마감·선행 조건을 알려주실래요?'\nelse:assert '원고' in reply and '당시 사용자 보고' in reply and '조용한 공간' in reply"
assert old in source
source=source.replace(old,"assert '쉬는' in reply")
source=source.replace("+(name=='Memory')","+1")
exec(compile(source,str(OLD/'web_core.py'),'exec'),globals())
