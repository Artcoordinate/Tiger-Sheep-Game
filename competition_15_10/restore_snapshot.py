"""Restore the optional training data without replacing a user's local work."""
import hashlib
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parent


def restore():
    home = ROOT/"training"
    if (home/"games.sqlite").is_file():
        return
    archive = ROOT/"resume.zip"
    if hashlib.sha256(archive.read_bytes()).hexdigest() != "91d887b7c884f01e751f8a098f32f5b8770600965c5d3e592bc2e2c72454d04e":
        raise ValueError("续训数据校验失败，请重新下载完整项目")
    if hashlib.sha256((home/"best.json").read_bytes()).hexdigest() != "acb3f38af4be6c186fe51233628ff60041fe7e4c16136aa8bc94e7cdec1cdc58":
        raise ValueError("比赛版本与续训快照不匹配，请使用新解压的目录")
    # Install the database last so a partial restore can be retried.
    with zipfile.ZipFile(archive) as z:
        files = {name:z.read(name) for name in z.namelist()}
    for model in ("policy_rl.pt","value_rl.pt"):
        files["initial/"+model] = (ROOT/"models"/model).read_bytes()
    for name in sorted(files,key=lambda n:n=="games.sqlite"):
        file = home/name
        if file.exists():
            if file.read_bytes()!=files[name]:
                raise FileExistsError("保留现有文件，停止恢复 "+str(file))
            continue
        file.parent.mkdir(exist_ok=True,parents=True)
        temp = file.with_suffix(".restore_tmp")
        temp.write_bytes(files[name])
        temp.replace(file)


if __name__=="__main__":
    restore()
    print("续训数据已就绪")
