"""Start the existing read-only MCP bridge with the installed agent interpreter."""
import os, sys, subprocess
from pathlib import Path, PureWindowsPath

def agent_python(env):
    profile=PureWindowsPath(env.get('LOCALAPPDATA',''))
    if not profile.is_absolute():
        raise RuntimeError('Nexus requires an absolute Windows local profile')
    return profile / 'NexusIA' / 'RemoteAgent' / '.venv' / 'Scripts' / 'python.exe'

def main():
    try:
        if os.name != 'nt': raise RuntimeError('Nexus requires Windows')
        executable=Path(agent_python(os.environ))
        if not executable.is_file(): raise RuntimeError('Nexus agent Python environment is missing; install the signed agent first')
        bridge=Path(__file__).resolve().with_name('bridge.py')
        return subprocess.call([str(executable),'-I','-X','utf8',str(bridge)],shell=False)
    except (OSError,RuntimeError) as exc:
        print(str(exc),file=sys.stderr)
        return 1
if __name__=='__main__': sys.exit(main())
