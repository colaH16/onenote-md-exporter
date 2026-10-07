#!/usr/bin/env python3
"""Reversible, offline numbering of an existing SilverBullet space.

Never re-export notes. Default is a private plan/backup only. Stop all writers
before --apply; keep the journal outside the space and outside public Git.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import posixpath
import re
import stat
from urllib.parse import quote, unquote, urlsplit


def digest(data):
    return hashlib.sha256(data).hexdigest()


def frontmatter(text):
    match = re.match(r'\A---\r?\n(.*?)\r?\n---(?:\r?\n|$)', text, re.S)
    return match.group(1) if match else ''


def value(text, key):
    match = re.search(r'^' + re.escape(key) + r': (\d+)\s*$', frontmatter(text), re.M)
    return int(match[1]) if match else None


def record_number(text, number):
    if value(text, 'onenote_filename_order') == number:
        return text
    if value(text, 'onenote_filename_order') is not None:
        return re.sub(r'(?m)^onenote_filename_order: \d+', f'onenote_filename_order: {number}', text, count=1)
    return re.sub(r'(?m)^(onenote_order: \d+)(\r?)$',
                  lambda m: m[0] + '\n' + f'onenote_filename_order: {number}', text, count=1)


class Plan:
    def __init__(self, root, corpus='OneNote/markdown', host='notes.cola16.app'):
        self.root = Path(root).resolve()
        self.corpus = corpus.strip('/')
        self.host = host
        self.files = {}
        self.directories = set()
        # Hidden files, Git/authentication data and caches are never read.
        for base, dirs, files in os.walk(self.root, followlinks=False):
            dirs[:] = [d for d in dirs if not d.startswith('.')]
            for name in dirs + [f for f in files if not f.startswith('.')]:
                p = Path(base) / name
                if p.is_symlink():
                    raise ValueError('Visible symlink; inspect before numbering: ' + str(p))
            self.directories.add(Path(base).relative_to(self.root).as_posix())
            for name in files:
                if not name.startswith('.'):
                    p = Path(base) / name
                    self.files[p.relative_to(self.root).as_posix()] = p.stat()
        self.texts = {p: (self.root/p).read_text() for p in self.files if p.endswith('.md')}
        self.numbers = {}
        nodes = {}
        groups = {}
        for page, text in self.texts.items():
            if not page.startswith(self.corpus + '/'):
                continue
            order = value(text, 'onenote_order')
            if order is None:
                continue
            number = (order + 1) * 10
            self.numbers[page] = number
            node = str(Path(page).parent) if Path(page).name == 'index.md' else page
            nodes[node] = page
            groups.setdefault(str(Path(node).parent), []).append(number)
        self.nodes = {}
        for node, page in nodes.items():
            name = Path(node).name
            old = value(self.texts[page], 'onenote_filename_order')
            if old is not None:
                prefix = re.match(r'^(\d+)-', name)
                if not prefix or int(prefix[1]) != old:
                    raise ValueError('Number marker/name mismatch: ' + page)
                name = name[len(prefix[0]):]
            width = max(4, len(str(max(self.numbers.values()))))
            new = f'{self.numbers[page]:0{width}d}-{name}'
            if new != Path(node).name:
                self.nodes[node] = new
        self.paths = {p: self.map_path(p) for p in self.files}
        destinations = list(self.paths.values())
        all_destinations = destinations + [self.map_path(p) for p in self.directories]
        folded = [p.casefold() for p in all_destinations]
        if len(folded) != len(set(folded)):
            raise ValueError('Case-insensitive path collision; no files changed')
        self.unresolved = set()
        self.links = 0

    def map_path(self, path):
        parts = Path(path).parts
        return '/'.join(self.nodes.get('/'.join(parts[:i+1]), part) for i, part in enumerate(parts))

    def target(self, source, url, wiki=False):
        """Resolve against the OLD tree; only existing local targets are changed."""
        raw = url
        parsed = urlsplit(url)
        external = bool(parsed.scheme or parsed.netloc)
        if external and not (parsed.scheme in ('http', 'https') and parsed.netloc == self.host):
            return raw
        if not parsed.path:
            return raw
        decoded = unquote(parsed.path)
        absolute = decoded.startswith('/')
        if external or absolute:
            candidates = [decoded.lstrip('/')]
        elif wiki and not decoded.startswith(('./','../')):
            candidates = [decoded, posixpath.normpath(posixpath.join(posixpath.dirname(source), decoded))]
        else:
            candidates = [posixpath.normpath(posixpath.join(posixpath.dirname(source), decoded))]
        found = None
        for candidate in candidates:
            for actual, suffix in ((candidate, ''), (candidate+'.md', '.md')):
                if actual in self.files:
                    found = actual, suffix
                    break
            if found:
                break
        if found is None:
            # Directory targets matter for navigation too.
            for candidate in candidates:
                if candidate in self.directories:
                    found = candidate, ''
                    break
        if found is None:
            self.unresolved.add((source, raw))
            return raw
        actual, omitted = found
        new_target = self.map_path(actual)
        if omitted:
            new_target = new_target[:-len(omitted)]
        if external or absolute:
            new = '/' + new_target
        elif wiki and candidates[0] == actual.removesuffix(omitted or '\0') and not decoded.startswith(('./','../')):
            new = new_target
        else:
            new = posixpath.relpath(new_target, posixpath.dirname(self.map_path(source)))
        # Preserve unchanged spelling (./, percent encoding, etc.).
        old_target = actual[:-len(omitted)] if omitted else actual
        if new_target == old_target and self.map_path(source) == source:
            return raw
        if external or '%' in parsed.path:
            new = quote(new, safe='/._-~')
        if external:
            new = parsed.scheme + '://' + parsed.netloc + new
        if parsed.query:
            new += '?' + parsed.query
        if parsed.fragment:
            new += '#' + parsed.fragment
        if new != raw:
            self.links += 1
        return new

    def inline(self, source, text):
        # Token spans avoid fragile global title replacements and protect code.
        edits = []
        i = 0
        while i < len(text):
            if text[i] == '`':
                m = re.match(r'`+', text[i:]); end = text.find(m[0], i+len(m[0]))
                i = end+len(m[0]) if end >= 0 else i+len(m[0]); continue
            if text.startswith('[[', i):
                end = text.find(']]', i+2)
                if end >= 0:
                    inside = text[i+2:end]; dest = inside.split('|', 1)[0]
                    edits.append((i+2, i+2+len(dest), self.target(source, dest, wiki=True)))
                    i = end+2; continue
            if text.startswith('](', i):
                start = i+2
                while start < len(text) and text[start].isspace(): start += 1
                if start < len(text) and text[start] == '<':
                    end = text.find('>', start+1)
                    if end >= 0:
                        edits.append((start+1,end,self.target(source,text[start+1:end])))
                        i=end+1;continue
                end=start; depth=0
                while end < len(text):
                    c=text[end]
                    if c=='\\': end+=2;continue
                    if c=='(': depth+=1
                    if c==')':
                        if depth==0:break
                        depth-=1
                    if c.isspace() and depth==0:break
                    end+=1
                dest=text[start:end]
                new=self.target(source,dest)
                # Bare destinations cannot contain raw whitespace.
                if new != dest and any(c.isspace() for c in new): new=quote(new,safe='/._-~%:#?=&')
                edits.append((start,end,new));i=end+1;continue
            i+=1
        for a,b,new in reversed(edits):text=text[:a]+new+text[b:]
        # Reference-style definitions and HTML image/link attributes.
        def reference(m):
            dest=m['angle'] or m['bare'];new=self.target(source,dest)
            return m[0].replace(dest, new if m['angle'] else quote(new,safe='/._-~%:#?=&'), 1)
        text=re.sub(r'(?m)^ {0,3}\[[^\]\n]+\]:\s*(?:<(?P<angle>[^>]+)>|(?P<bare>\S+))',reference,text)
        text=re.sub(r'(?i)(\b(?:src|href)=)([\"\'])([^\"\']+)\2',
                    lambda m:m[1]+m[2]+self.target(source,m[3])+m[2],text)
        return text

    def rewrite(self, source, text):
        out=[]; plain=[]; fence=None
        def flush():
            if plain:out.append(self.inline(source,''.join(plain)));plain.clear()
        for line in text.splitlines(keepends=True):
            m=re.match(r'^ {0,3}(`{3,}|~{3,})',line)
            if fence:
                out.append(line)
                if m and m[1][0]==fence[0] and len(m[1])>=len(fence) and not line[m.end():].strip():fence=None
            elif m:
                flush();out.append(line);fence=m[1]
            else:plain.append(line)
        flush()
        return ''.join(out)

    def outputs(self):
        return {p: record_number(self.rewrite(p,t), self.numbers[p]) if p in self.numbers
                else self.rewrite(p,t) for p,t in self.texts.items()}


def atomic_write(path, data, mode=0o600):
    import tempfile
    fd, temp=tempfile.mkstemp(prefix='.numbering-',dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as f:f.write(data);f.flush();os.fsync(f.fileno())
        os.chmod(temp,mode);os.replace(temp,path)
    finally:
        if os.path.exists(temp):os.unlink(temp)


def prepare(plan, journal):
    journal=Path(journal).resolve()
    if journal==plan.root or plan.root in journal.parents:
        raise ValueError('Journal must be outside the served space')
    journal.mkdir(mode=0o700,parents=True,exist_ok=False)
    (journal/'before').mkdir(mode=0o700)
    outputs=plan.outputs(); records=[]
    for n,(old,text) in enumerate(plan.texts.items()):
        raw=(plan.root/old).read_bytes(); new=outputs[old].encode()
        # read_text normalizes newlines; forbid hidden normalization.
        if raw.decode()!=text:raise ValueError('Non-LF input requires explicit review: '+old)
        if plan.paths[old]==old and raw==new:continue
        backup=f'{n:05}.md';(journal/'before'/backup).write_bytes(raw)
        records.append(dict(old=old,new=plan.paths[old],before=digest(raw),after=digest(new),backup=backup,
                            mode=stat.S_IMODE(plan.files[old].st_mode)))
    metadata=dict(version=1,root=str(plan.root),corpus=plan.corpus,host=plan.host,
                  rule='(onenote_order + 1) * 10; uniform width >= 4; hyphen separator',nodes=plan.nodes,
                  files=records,paths={p:n for p,n in plan.paths.items() if p!=n},
                  summary=dict(numbered_pages=len(plan.numbers),renamed_nodes=len(plan.nodes),
                               renamed_files=sum(p!=n for p,n in plan.paths.items()),
                               changed_markdown=len(records),rewritten_links=plan.links),
                  unresolved=sorted(plan.unresolved),status='prepared')
    atomic_write(journal/'manifest.json',json.dumps(metadata,ensure_ascii=False,indent=2).encode())
    return metadata,outputs


def apply(plan,journal,manifest,outputs):
    # Validate all source Markdown before the FIRST mutation.
    for record in manifest['files']:
        if digest((plan.root/record['old']).read_bytes())!=record['before']:
            raise ValueError('Source changed since preview: '+record['old'])
    operations=[]
    def save():atomic_write(journal/'operations.json',json.dumps(operations,ensure_ascii=False,indent=2).encode())
    for old,name in sorted(plan.nodes.items(),key=lambda kv:len(Path(kv[0]).parts),reverse=True):
        src=plan.root/old;dst=src.with_name(name)
        if dst.exists():raise ValueError('Destination appeared during apply: '+str(dst))
        operations.append(dict(kind='rename',old=old,new=dst.relative_to(plan.root).as_posix()));save()
        src.rename(dst)
    for record in manifest['files']:
        path=plan.root/record['new']
        if digest(path.read_bytes())!=record['before']:raise ValueError('Concurrent edit: '+record['new'])
        if record['before']!=record['after']:
            operations.append(dict(kind='write',path=record['new'],backup=record['backup']));save()
            atomic_write(path,outputs[record['old']].encode(),record['mode'])
    for record in manifest['files']:
        if digest((plan.root/record['new']).read_bytes())!=record['after']:raise ValueError('Verification failed')
    # Binary content was never opened or rewritten. Check inode, size and mtime.
    for old,info in plan.files.items():
        if old.endswith('.md'):continue
        now=(plan.root/plan.paths[old]).stat()
        if (info.st_ino,info.st_size,info.st_mtime_ns)!=(now.st_ino,now.st_size,now.st_mtime_ns):
            raise ValueError('Attachment identity changed: '+old)
    manifest['status']='applied-and-verified'
    atomic_write(journal/'manifest.json',json.dumps(manifest,ensure_ascii=False,indent=2).encode())


def rollback(journal):
    manifest=json.loads((journal/'manifest.json').read_text());root=Path(manifest['root'])
    operations=json.loads((journal/'operations.json').read_text())
    records={r['new']:r for r in manifest['files']}
    # Refuse overwriting later edits. Rollback is for a quiesced migration only.
    for op in operations:
        if op['kind']=='write':
            p=root/op['path'];r=records[op['path']]
            if p.exists() and digest(p.read_bytes()) not in (r['before'],r['after']):
                raise ValueError('Later edit; rollback needs manual merge: '+op['path'])
    for op in reversed(operations):
        if op['kind']=='write':
            p=root/op['path'];r=records[op['path']]
            atomic_write(p,(journal/'before'/op['backup']).read_bytes(),r['mode'])
        else:
            src=root/op['new'];dst=root/op['old']
            if src.exists() and not dst.exists():src.rename(dst)
            elif not dst.exists():raise ValueError('Rollback path missing')
    for r in manifest['files']:
        if digest((root/r['old']).read_bytes())!=r['before']:raise ValueError('Rollback mismatch')
    manifest['status']='rolled-back-and-verified'
    atomic_write(journal/'manifest.json',json.dumps(manifest,ensure_ascii=False,indent=2).encode())


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--space',type=Path);p.add_argument('--corpus',default='OneNote/markdown')
    p.add_argument('--host',default='notes.cola16.app');p.add_argument('--journal',type=Path,required=True)
    p.add_argument('--apply',action='store_true');p.add_argument('--rollback',action='store_true')
    args=p.parse_args();os.umask(0o077)
    if args.rollback:rollback(args.journal);print('Rollback verified');return
    if args.space is None:p.error('--space is required')
    plan=Plan(args.space,args.corpus,args.host);manifest,outputs=prepare(plan,args.journal)
    print(json.dumps(manifest['summary']),flush=True)
    if args.apply:apply(plan,args.journal,manifest,outputs);print('Applied and verified')


if __name__=='__main__':main()
