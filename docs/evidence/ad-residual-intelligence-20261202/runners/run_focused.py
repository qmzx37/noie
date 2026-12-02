import os,runpy,sys
from pathlib import Path
H=Path(__file__).resolve().parent
R=Path('C:/Users/qmzx3/noie-worktrees/ad-integration-20261130')
sys.path[:0]=['C:/Users/qmzx3/AppData/Roaming/Python/Python314/site-packages',
    'C:/Users/qmzx3/AppData/Local/Temp/noie-ad-core-four-20261202-1/deps',str(R/'backend/evals')]
out=H/'focused';out.mkdir(exist_ok=True);(out/'results').mkdir(exist_ok=True)
os.environ.update(NOIE_C_TEST_OUTPUT=str(out),DATABASE_URL='',OPENAI_API_KEY='',PYTHON_DOTENV_DISABLED='1')
sys.argv=[str(R/'backend/evals/residual_judgment_tests.py'),'--child',str(out),str(R),
    'RJ01','RJ02','RJ03','RJ04','RJ05','RJ06','SF02','SF03','SF04','SF05','SF06','SF07','SF08',
    'SF09','SF11','SF12','SF13','SF14','SF15','SF16','SF17','SF18','SF19']
runpy.run_path(str(R/'backend/evals/residual_judgment_tests.py'),run_name='__main__')
