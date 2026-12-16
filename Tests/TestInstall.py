"""Проверки установки в изолированных папках; настоящий профиль не меняется."""
import argparse
import contextlib
import importlib.util
import io
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


class Installation(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.package = self.base / 'комплект с пробелами'
        shutil.copytree(ROOT / 'ArtifactQualityLoop', self.package / 'ArtifactQualityLoop')
        spec = importlib.util.spec_from_file_location('install_under_test', ROOT / 'Install.py')
        self.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.module)
        self.module.ROOT = self.package
        self.skills = self.base / 'профиль/skills'
        self.agents = self.base / 'профиль/AGENTS.md'
        self.args = argparse.Namespace(skills_dir=self.skills, agents_file=self.agents,
                                       enable_automatic_use=False, check=False, dry_run=False)

    def run_install(self, **options):
        args = argparse.Namespace(**{**vars(self.args), **options})
        with contextlib.redirect_stdout(io.StringIO()):
            return self.module.run(args)

    def put_rules(self, text):
        self.agents.parent.mkdir(parents=True, exist_ok=True)
        self.agents.write_text(text, encoding='utf-8')

    def test_fresh_install_without_rule_changes(self):
        self.put_rules('Мои правила\n')
        self.assertEqual(self.run_install(), 0)
        self.assertEqual(self.agents.read_text('utf-8'), 'Мои правила\n')
        self.assertEqual(self.run_install(check=True), 0)
        self.assertEqual(len([p for p in self.skills.rglob('*') if p.is_file()]), 6)

    def test_dry_run_does_not_create_files(self):
        self.assertEqual(self.run_install(dry_run=True, enable_automatic_use=True), 0)
        self.assertFalse(self.skills.exists())
        self.assertFalse(self.agents.exists())

    def test_check_missing_install_does_not_create_files(self):
        self.assertEqual(self.run_install(check=True), 1)
        self.assertFalse(self.skills.exists())

    def test_automatic_rule_preserves_surrounding_text(self):
        original = 'Правило до\n\n' + self.module.START + '\nСтарая версия\n' + self.module.END + '\nПравило после\n'
        self.put_rules(original)
        self.run_install(enable_automatic_use=True)
        updated = self.agents.read_text('utf-8')
        self.assertTrue(updated.startswith('Правило до\n\n'))
        self.assertTrue(updated.endswith('\nПравило после\n'))
        backups = list(self.agents.parent.glob('backups/PersonalSkills/AgentsBeforeAutomaticUse-*.md'))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_text('utf-8'), original)

    def test_idempotent_install_creates_no_new_backups(self):
        self.put_rules('Другие правила\n')
        self.run_install(enable_automatic_use=True)
        first = {str(p): p.read_bytes() for p in self.agents.parent.rglob('*') if p.is_file()}
        self.run_install(enable_automatic_use=True)
        self.assertEqual(first, {str(p): p.read_bytes() for p in self.agents.parent.rglob('*') if p.is_file()})

    def test_update_backs_up_old_skill_and_keeps_unknown_file(self):
        self.run_install()
        target = self.skills / 'artifact-quality-loop/SKILL.md'
        target.write_text('Прежняя версия', encoding='utf-8')
        extra = target.parent / 'notes.txt'
        extra.write_text('Пользовательские заметки', encoding='utf-8')
        self.run_install()
        backups = list(self.agents.parent.glob('backups/PersonalSkills/SkillsBeforeUpdate-*/artifact-quality-loop/SKILL.md'))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_text('utf-8'), 'Прежняя версия')
        self.assertEqual(extra.read_text('utf-8'), 'Пользовательские заметки')
        self.assertEqual(self.run_install(check=True), 0)

    def test_drift_is_detected_and_check_does_not_fix_it(self):
        self.run_install()
        target = self.skills / 'artifact-quality-loop/SKILL.md'
        target.write_bytes(b'changed')
        self.assertEqual(self.run_install(check=True), 1)
        self.assertEqual(target.read_bytes(), b'changed')

    def test_damaged_or_repeated_markers_stop_before_mutation(self):
        for value in (self.module.START, self.module.END, self.module.END + self.module.START,
                      self.module.START * 2 + self.module.END):
            self.put_rules(value)
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.run_install(enable_automatic_use=True)
            self.assertFalse(self.skills.exists())
            self.assertEqual(self.agents.read_text('utf-8'), value)

    def test_missing_source_stops_before_mutation(self):
        (self.package / 'ArtifactQualityLoop/References/FailureCases.md').unlink()
        with self.assertRaises(ValueError):
            self.run_install()
        self.assertFalse(self.skills.exists())

    def test_private_extra_file_is_not_installed(self):
        (self.package / 'ArtifactQualityLoop/private.txt').write_text('Не устанавливать', encoding='utf-8')
        self.run_install()
        self.assertFalse((self.skills / 'artifact-quality-loop/private.txt').exists())

    def test_overlap_with_source_is_rejected(self):
        for folder, slug in ((self.package, 'ArtifactQualityLoop'),
                             (self.package / 'ArtifactQualityLoop/inside', 'nested'),
                             (self.package, '.')):
            with self.subTest(folder=folder):
                saved = self.module.SKILLS
                self.module.SKILLS = {'ArtifactQualityLoop': slug}
                try:
                    with self.assertRaises(ValueError):
                        self.run_install(skills_dir=folder)
                finally:
                    self.module.SKILLS = saved

    def test_rules_cannot_overwrite_skill_file(self):
        with self.assertRaises(ValueError):
            self.run_install(agents_file=self.skills / 'artifact-quality-loop/SKILL.md', enable_automatic_use=True)
        self.assertFalse(self.skills.exists())

    def test_directory_in_place_of_target_file_is_rejected(self):
        (self.skills / 'artifact-quality-loop/SKILL.md').mkdir(parents=True)
        with self.assertRaises(ValueError):
            self.run_install()
        self.assertFalse((self.skills / 'artifact-quality-loop/ThirtyCardsWalkthrough.md').exists())

    def test_new_profile_uses_agents_location(self):
        with patch.object(self.module.Path, 'home', return_value=self.base):
            self.assertEqual(self.module.default_skills_dir(), self.base / '.agents/skills')

    def test_existing_legacy_location_is_reused(self):
        old = self.base / '.codex/skills/artifact-quality-loop/SKILL.md'
        old.parent.mkdir(parents=True)
        old.write_text('Старый навык', encoding='utf-8')
        with patch.object(self.module.Path, 'home', return_value=self.base):
            self.assertEqual(self.module.default_skills_dir(), self.base / '.codex/skills')


if __name__ == '__main__':
    unittest.main()
