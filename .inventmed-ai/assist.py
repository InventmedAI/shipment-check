"""Офлайн-помощник для InventMed. Не выполняет команды проекта."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
import subprocess
import tempfile

A = Path(__file__).resolve().parent
ROOT = A.parent
MAP = 'docs/ai-map.md'


def path(rel):
    p = ROOT / rel
    if (not p.is_relative_to(ROOT) or '..' in p.parts or
            any(f.is_symlink() for f in (p, *p.parents) if f.is_relative_to(ROOT))):
        raise ValueError(f'небезопасный путь {rel}')
    return p


def read(rel):
    p = path(rel)
    if not p.is_file() or p.stat().st_size > 4_000_000:
        raise ValueError(f'нет обычного файла или превышен размер {rel}')
    return p.read_text(encoding='utf-8')


def data(rel):
    return json.loads(read('.inventmed-ai/' + rel))


def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()


def require(test, msg):
    if not test:
        raise ValueError(msg)


def preflight():
    manifest = data('manifest.json')
    require(len(manifest['files']) >= 60, 'неполная ведомость')
    for f, h in manifest['files'].items():
        require(digest(read(f)) == h, f'изменён компонент профиля {f}')
    ver = read('rules/VERSION').strip()
    cfg = read('service.yaml')
    versions = re.findall(r'^rules_version:\s*["\x27]?([\w.+-]+)["\x27]?[ \t]*$', cfg, re.M)
    require(versions == [ver] and ver == manifest['version'], 'не совпадает rules_version')
    require(read('SERVICE.md').strip(), 'пустой паспорт')
    for d in ('rules', 'skills'):
        for base in (d, '.cursor/' + d):
            for p in path(base).rglob('*'):
                s = p.relative_to(ROOT).as_posix()
                require(not p.is_symlink(), f'ссылка в профиле {s}')
                if p.is_file():
                    require(s in manifest['files'], f'посторонний компонент {s}')
                    if not s.startswith('.cursor/'):
                        require(read(s) == read('.cursor/' + s), 'расхождение ' + s)
    for folder in ('.agents','.claude','.cursor','.inventmed-ai'):
        for p in path(folder).rglob('*'):
            name=p.relative_to(ROOT).as_posix()
            require(not p.is_symlink() and not p.is_junction(), 'ссылка в профиле '+name)
            if p.is_file() and name not in ('.inventmed-ai/manifest.json','.inventmed-ai/architecture.json'):
                if '__pycache__' in p.parts and p.suffix=='.pyc':continue
                require(name in manifest['files'],'посторонний компонент '+name)
    for f in ('CLAUDE.local.md','AGENTS.override.md','.cursorrules'):
        require(not path(f).exists(),'посторонний компонент '+f)
    used = set()
    for item in data('workflows/routes.json').values():
        for name in item['steps']:
            read('skills/' + name + '/SKILL.md')
            used.add(name)
    require(len(used) == 25, 'не все 25 процедур подключены')
    return ver


def diagram():
    obj = data('architecture.json')
    nodes = obj['nodes']
    edges = obj['edges']
    require(isinstance(nodes, dict) and 2 <= len(nodes) <= 50 and 0 < len(edges) <= 120, 'размер схемы')
    lines = ['flowchart TD']
    for k, v in nodes.items():
        require(re.fullmatch(r'N[1-9]\d?', k) and re.fullmatch(r'[\w .(),/–-]{1,65}', v)
                and v.strip(), 'ожидаются идентификаторы N1…N99 и простые подписи')
        lines.append(f'    {k}["{v}"]')
    seen = set()
    for u, v, txt in edges:
        require(u in nodes and v in nodes and u != v and (u, v, txt) not in seen, 'неверная связь')
        require(re.fullmatch(r'[\w .(),/–-]{1,55}', txt) and txt.strip(), 'неверная подпись')
        seen.add((u, v, txt))
        lines.append(f'    {u} -->|"{txt}"| {v}')
    body = ('# Карта сервиса\n\nСхема строится из `.inventmed-ai/architecture.json`. '
            'Подтвердите узлы и связи по коду и `docs/architecture.md`. '
            'Карта сама по себе не доказывает доступность зависимостей.\n\n```mermaid\n' +
            '\n'.join(lines) + '\n```\n')
    return '<!-- InventMed generated ' + digest(body) + ' -->\n' + body


def update(target):
    p = path(MAP)
    if p.exists():
        prev = read(MAP)
        if prev == target:
            return
        first, _, body = prev.partition('\n')
        require(first == '<!-- InventMed generated ' + digest(body) + ' -->',
                'карта изменена вручную. Сохраните правку и согласуйте объединение')
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=p.parent,
                                     delete=False, newline='\n') as f:
        f.write(target)
    Path(f.name).replace(p)


def complete():
    require(read(MAP)==diagram(),'карта устарела. Сверьте связи, затем map --write')
    args=[sys.executable,'-I','-B','-X','utf8',str(path('.inventmed-ai/code_docs.py')),'check']
    result=subprocess.run(args,cwd=ROOT,encoding='utf-8',capture_output=True,timeout=60)
    require(result.returncode==0, result.stderr.strip() or 'не пройдена проверка документации')
    print(result.stdout.strip())


def run():
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest='action', required=True)
    for k in ('check', 'status', 'before', 'after'):
        sub.add_parser(k)
    sub.add_parser('map').add_argument('--write', action='store_true')
    sub.add_parser('route').add_argument('name', nargs='?')
    sub.add_parser('access').add_argument('operation')
    ns = cli.parse_args()
    ver = preflight()
    if ns.action == 'route':
        routes = data('workflows/routes.json')
        if ns.name:
            require(ns.name in routes, 'маршрут не найден')
            routes = {ns.name: routes[ns.name]}
        for name, item in routes.items():
            print(name, '–', item['when'], '\n ', ' → '.join(item['steps']), '\n ', item['stop'])
    elif ns.action == 'access':
        m = data('integrations/policy.json')
        require(m['network'] is False and m['actions'].get(ns.operation) == 'fixture',
                'операция запрещена профилем')
        print('Допустимо только на вымышленных данных. Подключений нет, операция не выполнялась.')
    elif ns.action == 'map':
        content = diagram()
        if ns.write:
            update(content)
            print('Готово', MAP)
        else:
            print(content)
    else:
        print('Профиль', ver, '· 13 правил · 25 процедур · копии совпадают')
        if ns.action in ('after', 'check', 'status'):
            complete()
            for doc in ('docs/architecture.md', 'docs/user-guide.md', 'docs/acceptance.md'):
                require(read(doc).strip(), 'нет описания ' + doc)
            print('Карта соответствует объявленным связям. Содержимое документов требует сверки.')
        print('Приложение, поведение ИИ, внешние системы и право выпуска не проверялись.')


if __name__ == '__main__':
    try:
        run()
    except (ValueError, OSError, TypeError, KeyError, AttributeError, RecursionError, subprocess.TimeoutExpired) as exc:
        print('СТОП –', exc, file=sys.stderr)
        sys.exit(1)

