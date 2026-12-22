"""Run three independent HTTP processes on one free web-service instance.

Gateway owns public port; control and synthetic agent listen only on loopback.
Upstream secrets are removed from the children's environment. Separate hosting
is still possible using the three standalone ASGI application entrypoints.
"""
import os
import signal
import subprocess
import sys
import time

def command(module,host,port):
    return [sys.executable,"-m","uvicorn",module, "--host",host,"--port",str(port)]

def child_environment():
    return {k:v for k,v in os.environ.items()
            if not k.startswith(("GEMINI_","GROQ_"))}

def start_internal_children(port):
    internal_url="http://127.0.0.1:"+str(port)
    control_env=child_environment() | {"GATEWAY_URL":internal_url}
    agent_env=child_environment() | {"GATEWAY_URL":internal_url}
    for name in ("NEXUS_ADMIN_KEY","DATABASE_URL","EVAL_TEAM_KEY"):
        agent_env.pop(name,None)
    control_env.pop("REFUND_TEAM_KEY",None)
    for env in (control_env,agent_env):
        env.pop("NEXUS_MANAGE_CHILDREN",None)
        env.pop("NEXUS_INTERNAL_SERVICES",None)
    processes=[]
    try:
        for module,child_port,env in (("nexus.control:app",8001,control_env),("nexus.agent:app",8002,agent_env)):
            processes.append(subprocess.Popen(command(module,"127.0.0.1",child_port),env=env))
        return processes
    except BaseException:
        for process in processes:
            process.terminate()
        raise

def stop_children(processes):
    for proc in processes:
        if proc.poll() is None:
            proc.terminate()
    deadline=time.monotonic()+12
    for proc in processes:
        try: proc.wait(timeout=max(.1,deadline-time.monotonic()))
        except subprocess.TimeoutExpired: proc.kill();proc.wait()

def main():
    stop=False
    processes=[]
    def terminate(*_):
        nonlocal stop
        stop=True
    signal.signal(signal.SIGINT,terminate)
    signal.signal(signal.SIGTERM,terminate)
    port=os.getenv("PORT","8000")
    if port in {"8001","8002"}:
        raise ValueError("Reserved internal port")
    gateway_env=dict(os.environ,NEXUS_INTERNAL_SERVICES="true")
    internal_url="http://127.0.0.1:"+port
    control_env=child_environment() | {"GATEWAY_URL":internal_url}
    agent_env=child_environment() | {"GATEWAY_URL":internal_url}
    # The refund app needs only its team credential, not admin or database access.
    for name in ("NEXUS_ADMIN_KEY","DATABASE_URL","EVAL_TEAM_KEY"):
        agent_env.pop(name,None)
    control_env.pop("REFUND_TEAM_KEY",None)
    gateway_env.pop("EVAL_TEAM_KEY",None)
    gateway_env.pop("REFUND_TEAM_KEY",None)
    try:
        definitions=[("nexus.control:app","127.0.0.1",8001,control_env),
                     ("nexus.agent:app","127.0.0.1",8002,agent_env),
                     ("nexus.gateway:app","0.0.0.0",port,gateway_env)]
        for module,host,p,env in definitions:
            processes.append(subprocess.Popen(command(module,host,p),env=env))
        while not stop:
            if any(proc.poll() is not None for proc in processes):
                return 1
            time.sleep(.2)
        return 0
    finally:
        for proc in processes:
            if proc.poll() is None:
                proc.terminate()
        deadline=time.monotonic()+12
        for proc in processes:
            try: proc.wait(timeout=max(.1,deadline-time.monotonic()))
            except subprocess.TimeoutExpired: proc.kill();proc.wait()

if __name__=="__main__":
    raise SystemExit(main())
