"""Loopback-only test bridge into the isolated container; no payload logging."""
import os, socket, subprocess, threading, time

children=[]
def serve(client):
    proc=subprocess.Popen(['docker','--context','desktop-linux','exec','-i','noie-ad-pg-20261130',
                           'busybox','nc','127.0.0.1','5432'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
    children.append(proc)
    def upload():
        try:
            while data:=client.recv(65536):
                proc.stdin.write(data);proc.stdin.flush()
        except (OSError,ValueError):pass
        finally:
            try:proc.stdin.close()
            except OSError:pass
    thread=threading.Thread(target=upload,daemon=True);thread.start()
    try:
        while data:=os.read(proc.stdout.fileno(),65536):client.sendall(data)
    except OSError:pass
    finally:
        client.close()
        if proc.poll() is None:proc.terminate()
        proc.wait(timeout=5)

with socket.socket() as listener:
    listener.bind(('127.0.0.1',15432));listener.listen(64);listener.settimeout(1)
    print('FORWARD_READY loopback15432 -> task-container loopback5432; no network exposure',flush=True)
    try:
        deadline=time.monotonic()+1800
        while time.monotonic()<deadline:
            try:client,_=listener.accept()
            except socket.timeout:continue
            threading.Thread(target=serve,args=(client,),daemon=True).start()
    except KeyboardInterrupt:pass
    finally:
        for proc in children:
            if proc.poll() is None:proc.terminate()
        print('FORWARD_STOPPED',flush=True)
