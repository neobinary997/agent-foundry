import re
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Skill:
    name: str
    document: str


def load_skills(config: object, root: Path) -> tuple[Skill, ...]:
    if not isinstance(config, dict) or config.keys() - {"enabled", "directories"}:
        raise ValueError("skills 配置无效")
    enabled = config.get("enabled", bool(config))
    if not isinstance(enabled, bool):
        raise ValueError("skills.enabled 必须是布尔值")
    if not enabled:
        return ()
    directories = config.get("directories")
    if (
        not isinstance(directories, list)
        or not directories
        or not all(isinstance(x, str) and x.strip() for x in directories)
    ):
        raise ValueError("需要指定 skills.directories")
    skills: dict[str, Skill] = {}
    for directory in directories:
        folder = root / directory
        if not folder.is_dir():
            raise ValueError(f"技能目录不存在 {folder}")
        for path in sorted(folder.glob("*/SKILL.md")):
            if path.is_symlink() or path.parent.is_symlink() or not path.is_file():
                raise ValueError("技能文件和子目录不能使用符号链接")
            document = path.read_text(encoding="utf-8")
            # 两端只共享纯文本指令，禁止通过扩展元数据注入 hooks 或工具权限。
            match = re.fullmatch(
                r"---\nname: ([a-z0-9-]{1,64})\ndescription: ([^\n]+)\n---\n(.+)", document, re.S
            )
            if (
                not match
                or not match[2].strip()
                or not match[3].strip()
                or match[1] != path.parent.name
            ):
                raise ValueError(f"{path} 需要与目录同名的 name、单行 description 和正文")
            name = match[1]
            if name in skills:
                raise ValueError(f"技能名称重复 {name}")
            skills[name] = Skill(name, document)
    if not skills:
        raise ValueError("技能目录中未发现 SKILL.md")
    return tuple(skills.values())


def install_skills(skills: tuple[Skill, ...], destination: Path) -> None:
    for skill in skills:
        folder = destination / skill.name
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "SKILL.md").write_text(skill.document, encoding="utf-8")
