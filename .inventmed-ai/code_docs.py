"""Сверка документации типового сервиса InventMed. Не импортирует приложение."""
import argparse
import ast
import hashlib
from pathlib import Path
import re
import sys
import tempfile
import warnings

ROOT = Path.cwd()
TARGET = 'docs/ai-observed.md'
SDK = 'packages/inventmed/client.py'
URLS = 'config/urls.py'
DOCS = ('SERVICE.md', 'docs/architecture.md', 'docs/acceptance.md', 'docs/user-guide.md')
SOURCES = ('service.yaml', 'contracts/openapi.yaml', 'docs/platform-openapi.yaml')
FUNC = (ast.FunctionDef, ast.AsyncFunctionDef)


def require(test, message):
    if not test:
        raise ValueError(message)


def path(name):
    p = ROOT / name
    require(p.is_relative_to(ROOT) and '..' not in p.parts, 'недопустимый путь')
    for part in (p, *p.parents):
        if part == ROOT:
            break
        require(not part.is_symlink() and not part.is_junction(), 'ссылка в пути ' + name)
    return p


def read(name):
    p = path(name)
    require(p.is_file() and p.stat().st_size <= 2_000_000, 'нужен обычный файл до 2 МБ – ' + name)
    return p.read_text(encoding='utf-8')


def sources():
    files = {k: read(k) for k in SOURCES}
    def failed(exc):
        raise exc

    for folder in ('app', 'config', 'packages/inventmed', 'templates'):
        suffix = '.html' if folder == 'templates' else '.py'
        start = path(folder)
        require(start.is_dir(), 'нет каталога ' + folder)
        # Path.walk без follow_symlinks. Ошибку чтения нельзя принять за пустой каталог.
        for parent, dirs, names in start.walk(on_error=failed):
            if '__pycache__' in dirs:
                dirs.remove('__pycache__')
            for name in dirs + names:
                entry = parent / name
                require(not entry.is_symlink() and not entry.is_junction(), 'ссылка внутри ' + folder)
                if not name.endswith(suffix) or name in dirs:
                    continue
                rel = entry.relative_to(ROOT).as_posix()
                require(re.fullmatch(r'[a-zA-Z_0-9/-]+\.(py|html)', rel), 'имя файла в ' + folder)
                require(len(files) < 512, 'слишком много файлов для учебного профиля')
                files[rel] = read(rel)
    require(URLS in files and SDK in files, 'проверьте config/urls.py и пакеты SDK')
    return files


def parse(source, filename):
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('ignore')
            return ast.parse(source)
    except (SyntaxError, ValueError) as exc:
        raise ValueError(f'{filename} – проверьте синтаксис, строка {getattr(exc, "lineno", "?")}') from None


def dotted(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return dotted(node.value) + '.' + node.attr
    return ''


def imports(tree, module):
    names = {}
    for node in tree.body:
        if isinstance(node, ast.ImportFrom):
            prefix = node.module or ''
            if node.level == 1:
                prefix = (module.rpartition('.')[0] + '.' + prefix).strip('.')
            for obj in node.names:
                names[obj.asname or obj.name] = prefix + '.' + obj.name
        elif isinstance(node, ast.Import):
            for obj in node.names:
                if obj.asname:
                    names[obj.asname] = obj.name
        elif isinstance(node, FUNC):
            names[node.name] = module + '.' + node.name
    return names


def resolve(node, names):
    head, sep, tail = dotted(node).partition('.')
    return names.get(head, head) + sep + tail


def location(file, node):
    return f'[{file}:{node.lineno}](../{file}#L{node.lineno})'


def literal(node):
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def sdk_index(tree):
    """Связывает self.ru = RuAPI(self) и RuAPI.item с адресом из request."""
    classes = {n.name: n for n in tree.body if isinstance(n, ast.ClassDef)}
    require('InventMed' in classes, 'класс InventMed не найден в SDK')
    result = {}
    for assignment in ast.walk(classes['InventMed']):
        if not isinstance(assignment, ast.Assign) or not isinstance(assignment.value, ast.Call):
            continue
        api = classes.get(dotted(assignment.value.func))
        target = dotted(assignment.targets[0])
        if not api or not target.startswith('self.'):
            continue
        for method in api.body:
            if not isinstance(method, FUNC) or method.name.startswith('_'):
                continue
            requests = [n for n in ast.walk(method) if isinstance(n, ast.Call)
                        and dotted(n.func) == 'self.client.request']
            if len(requests) != 1 or len(requests[0].args) < 2:
                continue
            verb, route = requests[0].args[:2]
            url = literal(route)
            if isinstance(route, ast.JoinedStr):
                url = ''.join('{' + v.value.id + '}' if isinstance(v, ast.FormattedValue)
                              and isinstance(v.value, ast.Name) else literal(v) or '?'
                              for v in route.values)
            result[target[5:] + '.' + method.name] = (literal(verb), url, method)
    require(result, 'нет распознанных операций SDK')
    return result


def endpoints(yaml):
    """Подмножество OpenAPI в исходных снимках. Полную схему проверяет владелец контракта."""
    result = {}
    lines = yaml.splitlines()
    require(lines.count('paths:') == 1, 'нужна секция paths в OpenAPI')
    route = operation = None
    for line in lines[lines.index('paths:') + 1:]:
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        if not line.startswith(' '):
            break
        if re.match(r'^  \S', line):
            route = line.strip().removesuffix(':')
            operation = None
        elif re.match(r'^    \S', line):
            operation = (line.strip().removesuffix(':').upper(), route)
            if operation[0] in ('GET', 'HEAD', 'POST', 'PUT', 'PATCH', 'DELETE', 'OPTIONS'):
                result[operation] = True
        elif operation in result and re.match(r'^      x-implementation: +planned\b', line):
            result[operation] = False
    require(result, 'проверьте пути OpenAPI и отступы')
    return result


def setting(yaml, key):
    values = re.findall(rf'^{key}:[ \t]*["\x27]?([a-z0-9/_-]+)["\x27]?[ \t]*$', yaml, re.M)
    require(len(values) == 1, 'проверьте service.yaml – ' + key)
    return values[0]


def routes(tree, functions):
    names = imports(tree, 'config.urls')
    patterns = []
    for statement in tree.body:
        if isinstance(statement, ast.Assign) and any(dotted(t) == 'urlpatterns' for t in statement.targets):
            require(not patterns, 'повторное определение urlpatterns')
        elif isinstance(statement, ast.AugAssign) and dotted(statement.target) == 'urlpatterns':
            require(isinstance(statement.op, ast.Add), 'неизвестное изменение urlpatterns')
        elif isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Call) and (
                dotted(statement.value.func) == 'urlpatterns.append'):
            patterns.extend(statement.value.args)
            continue
        else:
            require(not any(isinstance(n, ast.Name) and n.id == 'urlpatterns'
                            for n in ast.walk(statement)), 'динамическая таблица urlpatterns')
            continue
        require(isinstance(statement.value, (ast.List, ast.Tuple)), 'нужен явный список urlpatterns')
        patterns.extend(statement.value.elts)
    require(patterns, 'не найдены маршруты в ' + URLS)
    seen = {}
    for call in patterns:
        error = f'{URLS}:{call.lineno} – нужен path со статическим путём и функцией'
        require(isinstance(call, ast.Call) and resolve(call.func, names) == 'django.urls.path', error)
        kwargs = {arg.arg: arg.value for arg in call.keywords}
        route = literal(call.args[0] if call.args else kwargs.get('route'))
        handler = resolve(call.args[1] if len(call.args) > 1 else kwargs.get('view'), names)
        require(route is not None, error)
        require(len(route) <= 150 and not re.search(r'(?i)secret|api[_-]?key|access[_-]?token', route) and all(
            re.fullmatch(r'[a-z][a-z0-9_-]{0,29}|<(?:\w+:)?\w+>', segment)
            for segment in route.removesuffix('/').split('/') if route), error)
        require(handler in functions and re.fullmatch(r'[\w.]+', handler), error)
        url = '/' + route
        require(url not in seen, f'{URLS}:{call.lineno} – повтор пути')
        file, func = functions[handler]
        verbs = {'require_GET': 'GET', 'require_POST': 'POST', 'require_safe': 'GET, HEAD'}
        decorators = [dotted(d).split('.')[-1] for d in func.decorator_list]
        method = next((verbs[d] for d in decorators if d in verbs), '–')
        seen[url] = (handler, method, location(URLS, call), location(file, func))
    return seen


def sdk_sites(trees, index):
    groups = {key.split('.')[0] for key in index}
    constructors = {'inventmed.InventMed', 'inventmed.client.InventMed'}
    factories = constructors | {name + '.from_env' for name in constructors}
    for file, tree in trees.items():
        if file.startswith('packages/'):
            continue
        names = imports(tree, file[:-3].replace('/', '.'))
        def new_client(node):
            return isinstance(node, ast.Call) and resolve(node.func, names) in factories
        for scope in [tree] + [n for n in ast.walk(tree) if isinstance(n, FUNC)]:
            clients = set()
            if scope is not tree:
                clients.update(a.arg for a in scope.args.args + scope.args.kwonlyargs
                               if resolve(a.annotation, names) in constructors)
            # У вложенной функции свои переменные и места вызова.
            stack = list(reversed(scope.body))
            while stack:
                node = stack.pop()
                if isinstance(node, FUNC + (ast.ClassDef,)):
                    continue
                if isinstance(node, (ast.Assign, ast.AnnAssign)):
                    targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                    for target in targets:
                        if new_client(node.value) or dotted(node.value) in clients:
                            clients.add(dotted(target))
                        else:
                            clients.discard(dotted(target))
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                    obj = node.func.value
                    if isinstance(obj, ast.Attribute):
                        confirmed = new_client(obj.value) or dotted(obj.value) in clients
                        operation = obj.attr + '.' + node.func.attr
                        if confirmed or obj.attr in groups:
                            require(operation in index, f'{file}:{node.lineno} – сверьте метод с SDK')
                            yield operation, file, node, confirmed
                    if (dotted(obj) in clients or new_client(obj)) and node.func.attr != 'from_env':
                        raise ValueError(f'{file}:{node.lineno} – прямой или неизвестный вызов SDK')
                stack.extend(reversed(list(ast.iter_child_nodes(node))))


def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()


def build():
    files = sources()
    cfg, local_api, external_api = (files[k] for k in SOURCES)
    trees = {k: parse(v, k) for k, v in files.items() if k.endswith('.py')}
    functions = {file[:-3].replace('/', '.') + '.' + f.name: (file, f)
                 for file, tree in trees.items() for f in tree.body if isinstance(f, FUNC)}
    urls = routes(trees[URLS], functions)
    for key in ('health', 'ready'):
        require(setting(cfg, key) in urls, 'маршрут service.yaml отсутствует в коде – ' + key)
    for verb, url in endpoints(local_api):
        require(url in urls and (urls[url][1] == '–' or verb in urls[url][1].split(', ')),
                'маршрут контракта расходится с config/urls.py – ' + SOURCES[1])
    index = sdk_index(trees[SDK])
    api = endpoints(external_api)
    permissions = re.search(r'^permissions:\s*\n((?: +-[^\n]+\n?)+)', cfg, re.M)
    declared = set(re.findall(r'^ +- +([a-z_.]+) *$', permissions[1], re.M)) if permissions else set()
    service = setting(cfg, 'name')
    require(re.fullmatch('[a-z][a-z0-9-]{0,47}', service), 'сверьте имя сервиса')
    notes = []
    rows = []
    sites = {}
    for operation, file, call, confirmed in sdk_sites(trees, index):
        verb, url, method = index[operation]
        at = f'{file}:{call.lineno}'
        require(api.get((verb, url)) and re.fullmatch(r'/v\d+/(?:[a-z0-9_/{\}-]+)', url),
                at + ' – метод SDK не подтверждён в docs/platform-openapi.yaml или отмечен planned')
        right = operation.partition('.')[0] + '.read'
        require(right in declared, at + ' – в service.yaml не заявлено ' + right)
        if not confirmed:
            notes.append(at + ' – совпало имя метода, подтвердите тип клиента SDK')
        sites.setdefault(file, set()).add(operation)
        rows.append(f'| `{operation}` | `{verb} {url}` | `{right}` | {location(file, call)}'
                    f'{" · тип не подтверждён" if not confirmed else ""} | {location(SDK, method)} |')
    text = [f'# {service} · связи по исходному коду', '',
            'Статический разбор. Указаны места вызовов, включая условные ветки. '
            'Доступность API, выдача прав и выполнение сценариев требуют отдельных доказательств.', '',
            '## Связи модулей', '', '```mermaid', 'flowchart LR',
            '    U["config.urls"]']
    modules = {v[0].rpartition('.')[0] for v in urls.values()}
    modules.update(file[:-3].replace('/', '.') for file in sites)
    for i, module in enumerate(sorted(modules)):
        file = module.replace('.', '/') + '.py'
        text.append(f'    M{i}["{module}"]')
        count = sum(v[0].rpartition('.')[0] == module for v in urls.values())
        if count:
            text.append(f'    U -->|"path × {count}"| M{i}')
        ops = sorted(sites.get(file, ()))
        if ops:
            label = ' · '.join(ops) if len(ops) <= 2 else f'Методов SDK × {len(ops)}'
            text.append(f'    M{i} -->|"{label}"| SDK["SDK inventmed"]')
        names = imports(trees[file], module)
        calls = {resolve(n.func, names) for n in ast.walk(trees[file]) if isinstance(n, ast.Call)}
        for callee, label, target in (('django.shortcuts.render', 'render', 'HTML'),
                                      ('csv.writer', 'csv.writer', 'CSV'),
                                      ('app.domain.rows_from_search', 'rows_from_search', 'app.domain')):
            if callee in calls:
                text.append(f'    M{i} -->|"{label}"| M{i}_{label.split(".")[0]}["{target}"]')
        if any(isinstance(n, ast.Attribute) and dotted(n) == 'request.session'
               for n in ast.walk(trees[file])):
            text.append(f'    M{i} -->|"request.session"| Session["Сессия Django"]')
    text.extend(['```', '', '## Маршруты Django', '',
                 'Пути указаны до добавления внешнего префикса. «–» означает, что ограничение '
                 'метода по известным декораторам не установлено статическим разбором.', '',
                 '| Путь | Метод | Обработчик | Маршрут | Функция |', '|---|---|---|---|---|'])
    for url, (handler, method, route_ref, func_ref) in urls.items():
        text.append(f'| `{url}` | {method} | `{handler}` | {route_ref} | {func_ref} |')
    text.extend(['', '## Обращения к платформе', '',
                 'Адрес взят из SDK и сопоставлен с локальной копией OpenAPI. '
                 'Права указаны по соглашению шаблона и сверены с заявкой в `service.yaml`.', ''])
    if rows:
        text.extend(['| Метод SDK | Операция | Заявлено | Вызов | Реализация |',
                     '|---|---|---|---|---|', *sorted(rows)])
    else:
        text.append('Прямых вызовов вида `клиент.группа.метод(...)` не найдено.')
    fingerprint = digest(''.join(f'{name}={digest(files[name])}\n' for name in sorted(files)))
    text.extend(['', '## Сверка', '',
                 'Область анализа и ограничения описаны в [инструкции](../.inventmed-ai/code-docs.md). '
                 'Пояснения и проектные решения храните в [архитектуре](architecture.md).', '',
                 f'Входные файлы · {len(files)} · SHA-256 `{fingerprint}`', ''])
    body = '\n'.join(text)
    return header(body) + '\n' + body, service, set().union(*sites.values()), notes


def header(body):
    return '<!-- InventMed code_docs ' + digest(body) + ' -->'


def update(new):
    target = path(TARGET)
    before = read(TARGET) if target.exists() else None
    if before == new:
        return
    if before is not None:
        first, _, body = before.partition('\n')
        require(first == header(body), TARGET + ' изменён вручную. Сохраните правку и сверьте версии')
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', newline='\n',
                                     dir=target.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(new)
            f.close()
            require(before == (read(TARGET) if path(TARGET).exists() else None),
                    TARGET + ' изменён во время записи')
            tmp.replace(target)
        finally:
            tmp.unlink(missing_ok=True)


def field(text, label):
    match = re.search(rf'^[ \t]*(?:[-*] +)?(?:{label}) *(?::|[–—-]) *(.+)$',
                      text.replace('**', '').replace('`', ''), re.I | re.M)
    return match[1].strip() if match else ''


def documents(service, calls, strict):
    contents = [read(name) for name in DOCS]
    brief, architecture, acceptance, guide = contents
    errors = []
    def check(test, i, reason):
        if not test:
            errors.append(DOCS[i] + ' – ' + reason)

    for i, text in enumerate(contents):
        stub = (r'\b(?:TODO|TBD|FIXME|XXX|заглушка|уточнить позднее)\b|'
                r'\[(?:укажите|вставьте|заполните|[. …]+)[^\]\n]*\]|'
                r'(?:^|[:|–]) *(?:\?+|…|\.{3,}|_{3,}|<[^>\n]+>) *(?:$|\|)')
        check(len(re.findall(r'\w+', text)) >= 12 and not re.search(stub, text, re.I | re.M),
              i, 'пустой документ или заглушка')
    check(field(brief, 'Имя|Сервис').split(' ')[0].strip(',') == service, 0,
          'имя должно совпадать с service.yaml')
    for label in ('Владелец(?: результата)?', 'Задача', 'Вход', 'Результат', 'Границы'):
        check(len(re.findall(r'\w', field(brief, label))) >= 3, 0, 'заполните поле «' + label.split('(')[0] + '»')
    check(field(brief, 'При[её]мка|Критерии') or re.search(r'^#+ +Критерии\b', brief, re.M),
          0, 'укажите приёмку или критерии')

    for i, rules in (
        (1, [('обработк|обработчик|сервер|app/|django', 'обработка запроса'),
             ('доступ|роль|роли|авторизац|аутентификац', 'доступ'),
             ('хран|сесси|баз[аеуы] данных|БД', 'хранение'),
             ('ошиб|отказ|сбо[йеияю]|таймаут', 'действия при сбое')]),
        (2, [('действи|сценари|случа', 'сценарий проверки'),
             ('свидетельств|доказател|подтвержден', 'свидетельство')]),
        (3, [('войд|вход|войти|откро|откры|доступ', 'как открыть сервис'),
             ('введ|ввод|загруз|ввест|выбер|укаж|встав|данны', 'исходные данные'),
             ('нажм|нажат|запуст|отправ|запуск|действи', 'действие'),
             ('результат|таблиц|отч[её]т|скача|увид|ответ', 'результат')])):
        for pattern, topic in rules:
            check(re.search(pattern, contents[i], re.I), i, 'не найден раздел по теме «' + topic + '»')
    rows = [[cell.strip(' `*') for cell in row.strip().strip('|').split('|')]
            for row in acceptance.splitlines() if row.strip().startswith('|')]
    check(any(len(r) >= 3 and all(re.search(r'\w', c) for c in r) for r in rows[1:]),
          2, 'нужна заполненная строка таблицы по шаблону')
    declared = field(architecture, 'Вызовы SDK')
    if declared:
        listed = set() if declared.lower() == 'нет' else set(re.split(r'[, ]+', declared))
        check(listed == calls, 1, 'строка «Вызовы SDK» расходится с кодом')
    if strict:
        check(service != 'example-service' and 'После интервью замени' not in brief,
              0, 'замените учебный паспорт подтверждённым заданием')
        check(field(brief, 'Этап') and re.search(r'Далее *(?:[–—:-]) *\w', brief, re.I),
              0, 'укажите этап и следующий шаг')
        check('ai-observed.md' in architecture, 1, 'укажите ссылку на ai-observed.md')
        check(re.search(r'ошиб|сбо[йеияю]|не получ|отказ|повтор', guide, re.I),
              3, 'опишите действия при сбое')
        criteria = set(re.findall(r'\bC\d{2,}\b', brief))
        check(criteria, 0, 'укажите критерии с ID вида C01')
        check(field(acceptance, 'Проверяется') and re.search(r'Режим *(?:[–—:-]) *\w', acceptance, re.I),
              2, 'укажите проверяемую версию и режим')
        examiner = field(acceptance, 'Кто проверил и когда')
        check(re.search(r'\b(?:\d{4}-\d\d-\d\d|\d\d\.\d\d\.\d{4})\b', examiner)
              and re.search(r'[а-яА-ЯёЁA-Za-z]{2,}', examiner), 2, 'нужны проверяющий и дата')
        for cid in sorted(criteria):
            matching = [r for r in rows if re.match(cid + r'\b', r[0])]
            check(matching and all(len(r) == 5 and all(re.search(r'\w', c) for c in r)
                                   and r[3].lower() in {'пройдено', 'не применимо'} for r in matching),
                  2, cid + ' – проверьте ожидание, факт, статус и основание по каждой строке')
    if re.search(r'характеристик', field(brief, 'Задача'), re.I) and 'ru.characteristics' not in calls:
        print('Сверьте источник характеристик из паспорта. Прямой вызов ru.characteristics не найден.')
    if errors:
        raise ValueError('\n'.join(errors))


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest='action', required=True)
    sub.add_parser('render', allow_abbrev=False).add_argument('--write', action='store_true')
    sub.add_parser('check')
    sub.add_parser('readiness')
    args = cli.parse_args()
    require(sys.version_info >= (3, 12), 'нужен Python 3.12')
    require(Path(__file__).absolute() == path('.inventmed-ai/code_docs.py'),
            'запустите из корня подготовленного проекта')
    content, service, calls, notes = build()
    if args.action == 'render':
        if args.write:
            update(content)
            print('Сформирован', TARGET)
        else:
            print(content, end='')
        return
    require(path(TARGET).exists() and read(TARGET) == content,
            TARGET + ' отсутствует, изменён вручную или устарел. Сначала сверьте предпросмотр render')
    for note in notes:
        print('Внимание –', note)
    strict = args.action == 'readiness'
    documents(service, calls, strict)
    require(not strict or not notes, 'уточните типы клиентов SDK')
    print('Снимок кода актуален. Проверена ' +
          ('структура документов и протокола.' if strict else 'базовая структура 4 документов.'))
    print('Работа приложения, достоверность свидетельств и решение о приёмке не проверялись.')


if __name__ == '__main__':
    try:
        main()
    except (OSError, UnicodeError, RecursionError, OverflowError):
        sys.exit('СТОП – проверьте пути, права, кодировку UTF-8 и сложность исходников')
    except ValueError as exc:
        sys.exit('СТОП – ' + str(exc))
