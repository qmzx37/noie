"""Resume only our labelled container; retain all resources at exit."""
import json,subprocess,sys,time
from pathlib import Path
H=Path(__file__).resolve().parent
record=json.loads((H/'PG_BOOTSTRAP.json').read_text())
def docker(*a):
    return subprocess.run(['docker','--context','desktop-linux',*a],capture_output=True,text=True,check=True).stdout.strip()
item=json.loads(docker('inspect',record['container_id']))[0]
assert item['Name']=='/noie-ad-pg-20261130'
assert item['Config']['Labels']['noie.approved-execution']==record['marker']
assert item['Image']==record['image']
assert item['HostConfig']['PortBindings']=={'5432/tcp':[{'HostIp':'127.0.0.1','HostPort':'15432'}]}
assert len(item['Mounts'])==1 and item['Mounts'][0]['Name']=='noie-ad-pg-20261130-data'
assert set(item['NetworkSettings']['Networks'])=={'noie-ad-pg-20261130-net'}
forward=None
try:
    docker('start',record['container_id'])
    forward=subprocess.Popen([sys.executable,str(H/'pg_loopback_forward.py')],stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)
    time.sleep(1)
    assert forward.poll() is None,'loopback bridge startup failed'
    p=subprocess.run([sys.executable,str(H/'pg_verify.py'),*sys.argv[1:]])
    print('VERIFICATION_EXIT',p.returncode)
finally:
    if forward is not None:
        forward.terminate();forward.wait(timeout=10)
    docker('stop','--time','15',record['container_id'])
    print('TASK_CONTAINER_STOPPED; volumes and databases retained')
