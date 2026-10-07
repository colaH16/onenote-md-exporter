import importlib.util
from pathlib import Path
import tempfile
import unittest

spec=importlib.util.spec_from_file_location('numbering',Path(__file__).parents[1]/'scripts/number_onenote_pages.py')
n=importlib.util.module_from_spec(spec);spec.loader.exec_module(n)


def note(order,body=''):
    return f'---\ntitle: "Original"\nonenote_order: {order}\n---\n{body}'


class NumberingTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.base=Path(self.temp.name);self.root=self.base/'space';self.root.mkdir()
        self.prefix='OneNote/markdown/Notebook/Section/'

    def put(self,name,text):
        p=self.root/self.prefix/name;p.parent.mkdir(parents=True,exist_ok=True)
        p.write_text(text);return p

    def test_offset_uniform_four_digits_and_parent(self):
        self.put('Parent/index.md',note(0));self.put('Parent/Child.md',note(13))
        self.put('High.md',note(104));self.put('_index.md','no order')
        plan=n.Plan(self.root)
        self.assertEqual(plan.map_path(self.prefix+'Parent/Child.md'),self.prefix+'0010-Parent/0140-Child.md')
        self.assertEqual(plan.map_path(self.prefix+'High.md'),self.prefix+'1050-High.md')
        self.assertEqual(plan.map_path(self.prefix+'_index.md'),self.prefix+'_index.md')

    def test_link_styles_and_code_untouched(self):
        self.put('Other (a).md',note(1));self.put('Parent/index.md',note(0))
        body='[relative](../Other%20%28a%29.md#Heading)\n'
        body+='[absolute](</'+self.prefix+'Other (a)#Heading>)\n'
        body+='[['+self.prefix+'Other (a)|label]]\n'
        body+='[site](https://notes.cola16.app/'+self.prefix+'Other%20%28a%29)\n'
        body+='[reference]: <../Other (a).md>\n'
        body+='<img src="../../file.png">\n'
        body+='`[code](../Other%20%28a%29.md)`\n```bash\n[code](../Other%20%28a%29.md)\n```\n'
        p=self.put('Parent/Child.md',note(13,body));plan=n.Plan(self.root)
        output=plan.outputs()[p.relative_to(self.root).as_posix()]
        self.assertIn('../0020-Other%20%28a%29.md#Heading',output)
        self.assertIn('0020-Other (a)#Heading>',output)
        self.assertIn('0020-Other (a)|label]]',output)
        self.assertIn('`[code](../Other%20%28a%29.md)`',output)
        self.assertIn('```bash\n[code](../Other%20%28a%29.md)\n```',output)

    def test_assets_and_external_unaffected(self):
        self.put('Page.md',note(0,'![image](Page.assets/image.png)\n[external](https://example.org/Page)'))
        self.put('Page.assets/image.png','binary fixture')
        plan=n.Plan(self.root);result=plan.outputs()[self.prefix+'Page.md']
        self.assertIn('Page.assets/image.png',result)
        self.assertIn('https://example.org/Page',result)

    def test_apply_idempotence_rollback_all_bytes(self):
        self.put('Parent/index.md',note(0,'[child](Child)'))
        self.put('Parent/Child.md',note(1,'![x](asset.png)'));self.put('Parent/asset.png','fixture')
        original={p.relative_to(self.root):p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
        plan=n.Plan(self.root);journal=self.base/'journal'
        manifest,outputs=n.prepare(plan,journal);n.apply(plan,journal,manifest,outputs)
        again=n.Plan(self.root)
        self.assertFalse(again.nodes)
        self.assertEqual(again.outputs(),again.texts)
        n.rollback(journal)
        restored={p.relative_to(self.root):p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
        self.assertEqual(original,restored)

    def test_collision_refused(self):
        self.put('Page.md',note(0));self.put('0010-Page.md','manual')
        with self.assertRaises(ValueError):n.Plan(self.root)

    def test_number_in_original_title_preserved(self):
        self.put('3 install.md',note(2));plan=n.Plan(self.root)
        self.assertEqual(plan.map_path(self.prefix+'3 install.md'),self.prefix+'0030-3 install.md')

    def test_concurrent_edit_refused(self):
        source=self.put('Page.md',note(0));plan=n.Plan(self.root);journal=self.base/'journal'
        manifest,outputs=n.prepare(plan,journal);source.write_text('later edit')
        with self.assertRaises(ValueError):n.apply(plan,journal,manifest,outputs)
        self.assertEqual(source.read_text(),'later edit')


if __name__=='__main__':unittest.main()
