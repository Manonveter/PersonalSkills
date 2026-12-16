"""Установить ArtifactQualityLoop и по желанию включить самостоятельный выбор."""
import argparse
from datetime import datetime
import json
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parent
SKILLS = {'ArtifactQualityLoop': 'artifact-quality-loop'}
SKILL_FILES = (
    'SKILL.md', 'ThirtyCardsWalkthrough.md', 'agents/openai.yaml',
    'References/Adaptation.md', 'References/Verification.md', 'References/FailureCases.md',
)
START = '<!-- personal-skills:auto:start -->'
END = '<!-- personal-skills:auto:end -->'
RULE = f'''{START}
## Автоматический выбор личных навыков

Для многоэтапной работы с карточками, иллюстрациями, документами, презентациями или другими результатами с исходниками, проверками, версиями и правками самостоятельно применяй доступный `artifact-quality-loop`. Он ведёт от понимания задачи до завершения; выбирай нужный начальный этап по текущему состоянию, не начинай согласованную работу заново.

Не жди, что человек вспомнит техническое имя навыка. Кратко сообщи о его применении. Для короткой очевидной правки используй соразмерную проверку без большого опроса и лишних документов. Используй уже принятые решения; частные нормы другого проекта не переноси. Навык не расширяет разрешения на изменение файлов, удаление, Git, публикацию или внешние действия.
{END}'''


def default_skills_dir():
    home = Path.home()
    for folder in (home / '.codex/skills', home / '.agents/skills'):
        if (folder / 'artifact-quality-loop/SKILL.md').is_file():
            return folder
    return home / '.agents/skills'


def update_rules(text):
    starts, ends = text.count(START), text.count(END)
    if starts or ends:
        if starts != 1 or ends != 1 or text.index(START) > text.index(END):
            raise ValueError('Повреждены метки личных навыков: правила не изменены')
        return text[:text.index(START)] + RULE + text[text.index(END) + len(END):]
    return text.rstrip() + ('\n\n' if text.strip() else '') + RULE + '\n'


def run(args):
    mappings = []
    for folder, slug in SKILLS.items():
        source = ROOT / folder
        if not (source / 'SKILL.md').is_file():
            raise ValueError('Не найден исходник навыка: ' + folder)
        target = args.skills_dir / slug
        source_abs, target_abs = source.resolve(), target.resolve()
        if source_abs == target_abs or source_abs in target_abs.parents or target_abs in source_abs.parents:
            raise ValueError('Папки исходника и установки не должны пересекаться')
        if target.exists() and not target.is_dir():
            raise ValueError('Вместо папки установки существует файл')
        for name in SKILL_FILES:
            path, destination = source / name, target / name
            if not path.is_file():
                raise ValueError('Не найден обязательный файл навыка: ' + name)
            if destination.exists() and not destination.is_file():
                raise ValueError('Вместо устанавливаемого файла существует каталог: ' + name)
            mappings.append((path, destination))
        agents_abs = args.agents_file.resolve()
        if (agents_abs == source_abs or source_abs in agents_abs.parents or
                agents_abs == target_abs or target_abs in agents_abs.parents):
            raise ValueError('Общий файл правил должен находиться вне исходника и установленного навыка')
    old_rules = args.agents_file.read_text('utf-8-sig') if args.agents_file.is_file() else ''
    new_rules = update_rules(old_rules) if args.enable_automatic_use else old_rules
    if args.check:
        different = [str(b) for a, b in mappings if not b.is_file() or a.read_bytes() != b.read_bytes()]
        if args.enable_automatic_use and new_rules != old_rules:
            different.append(str(args.agents_file))
        print(json.dumps({'готово': not different, 'отличающиесяФайлы': different}, ensure_ascii=False))
        return 1 if different else 0
    if args.dry_run:
        print(json.dumps({'копирование': [{'из': str(a), 'в': str(b)} for a, b in mappings],
                          'обновитьОбщееПравило': new_rules != old_rules}, ensure_ascii=False, indent=2))
        return 0
    # Сначала сохраняются все перезаписываемые файлы; посторонние файлы не удаляются.
    changed = [(a, b) for a, b in mappings if not b.is_file() or a.read_bytes() != b.read_bytes()]
    stamp = datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    skill_backup = None
    previous = [(a, b) for a, b in changed if b.is_file()]
    if previous:
        skill_backup = args.agents_file.parent / 'backups/PersonalSkills' / ('SkillsBeforeUpdate-' + stamp)
        for _, target in previous:
            saved = skill_backup / target.relative_to(args.skills_dir)
            saved.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(target, saved)
    backup = None
    if new_rules != old_rules and args.agents_file.is_file():
        backup = args.agents_file.parent / 'backups/PersonalSkills' / ('AgentsBeforeAutomaticUse-' + stamp + '.md')
        backup.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(args.agents_file, backup)
    for source, target in mappings:
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.is_file() or source.read_bytes() != target.read_bytes():
            shutil.copyfile(source, target)
    if new_rules != old_rules:
        args.agents_file.parent.mkdir(parents=True, exist_ok=True)
        args.agents_file.write_text(new_rules, encoding='utf-8')
    assert all(a.read_bytes() == b.read_bytes() for a, b in mappings)
    print(json.dumps({'установленоНавыков': len(SKILLS), 'файлов': len(mappings),
                      'автоматическийВыбор': args.enable_automatic_use,
                      'копияПрежнихПравил': str(backup) if backup else None,
                      'копияПрежнегоНавыка': str(skill_backup) if skill_backup else None,
                      'папкаНавыков': str(args.skills_dir)}, ensure_ascii=False))
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--skills-dir', type=Path, default=default_skills_dir())
    parser.add_argument('--agents-file', type=Path, default=Path.home() / '.codex/AGENTS.md')
    parser.add_argument('--enable-automatic-use', action='store_true')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--dry-run', action='store_true')
    mode.add_argument('--check', action='store_true')
    args = parser.parse_args()
    try:
        return run(args)
    except (OSError, ValueError) as error:
        parser.exit(2, 'Установка остановлена: ' + str(error) + '\n')


if __name__ == '__main__':
    raise SystemExit(main())
