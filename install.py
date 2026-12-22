"""Install from the extracted directory. Does not access or modify KompasAgent."""
import datetime
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import tomllib

HERE = Path(__file__).resolve().parent
NAME = "cad_learning"
SKILL = "cad-learning-workflow"

def setup(config, skill, executable, server):
    config = Path(config)
    skill = Path(skill)
    old = config.read_bytes() if config.exists() else b""
    parsed = tomllib.loads(old.decode("utf-8-sig"))
    desired = {"command":str(executable),"args":[str(server)]}
    servers=parsed.get("mcp_servers",{})
    existing = servers.get(NAME)
    source = HERE/"skills"/SKILL/"SKILL.md"
    if existing is not None and existing != desired:
        raise RuntimeError("Конфликт mcp_servers.cad_learning. Существующая настройка не изменена.")
    if skill.exists() and skill.read_bytes() != source.read_bytes():
        raise RuntimeError("Конфликт существующего навыка. Настройки не изменены.")
    if existing is None:
        block = "\n\n[mcp_servers.cad_learning]\ncommand = "+json.dumps(desired["command"],ensure_ascii=False)+"\nargs = "+json.dumps(desired["args"],ensure_ascii=False)+"\n"
        new = old + block.encode("utf-8")
        check = tomllib.loads(new.decode("utf-8-sig"))
        if check.get("mcp_servers",{}).get(NAME)!=desired:
            raise RuntimeError("Не удалось сформировать корректный config.toml")
        config.parent.mkdir(parents=True,exist_ok=True)
        if config.exists():
            stamp=datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
            backup=config.with_name(config.name+".cad-learning-"+stamp+".bak")
            shutil.copy2(config,backup)
            print("Backup:",backup)
        with tempfile.NamedTemporaryFile(dir=config.parent,delete=False) as f:
            tmp=Path(f.name)
            f.write(new)
        try:
            if (config.read_bytes() if config.exists() else b"")!=old:
                raise RuntimeError("Настройки изменились параллельно; повторите установку после закрытия Codex")
            os.replace(tmp,config)
        finally:
            tmp.unlink(missing_ok=True)
    skill.parent.mkdir(parents=True,exist_ok=True)
    if not skill.exists():
        shutil.copyfile(source,skill)

def main():
    if sys.version_info < (3,11):
        raise SystemExit("Требуется Python 3.11 или новее")
    env=HERE/".venv"
    exe=env/("Scripts/python.exe" if os.name=="nt" else "bin/python")
    if not exe.exists():
        subprocess.run([sys.executable,"-m","venv",str(env)],check=True)
    subprocess.run([str(exe),"-m","pip","install","-r",str(HERE/"requirements.txt")],check=True)
    subprocess.run([str(exe),str(HERE/"tests"/"test_server.py")],check=True)
    home=Path(os.environ.get("CODEX_HOME") or Path.home()/".codex")
    skill=Path.home()/".agents"/"skills"/SKILL/"SKILL.md"
    setup(home/"config.toml",skill,exe,HERE/"server.py")
    print("Готово. Перезапустите Codex. Сервер: cad_learning. Навык: cad-learning-workflow.")
    print("Не перемещайте эту папку после установки.")
if __name__=="__main__":
    try:
        main()
    except Exception as e:
        print("Ошибка установки:",e,file=sys.stderr)
        sys.exit(1)
