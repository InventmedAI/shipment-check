"""Локальная карточка одной задачи. Никаких вызовов моделей, Git или внешних систем."""
import argparse
import datetime
import hashlib
import json
import os
from pathlib import Path
import subprocess
import re
import sys
import tempfile
import uuid

HOME = Path(__file__).resolve().parent
ROOT = HOME.parent
sys.path.insert(0, str(HOME))
import assist
from assist import require, path, read, data

STORE = ROOT / '.inventmed-local'
JOURNAL = STORE / 'task.json'
BLOCKED = {'request-environment','release-service','manage-access','rollback-service','retire-service'}
EVIDENCE = {'run-tests','local-run','review-service','accept-service','security-review','prototype-service','evaluate-agent'}
DESIGN = {'prototype-service'}
READ = {'status','handoff','history','suggest'}
WATCH = {'.py','.md','.mdc','.html','.css','.js','.ts','.json','.toml','.txt','.yaml','.yml','.sql','.sh','.svg','.csv','.ini','.cfg','.lock','.mk'}
IGNORED = {'.git','.venv','.inventmed-local','__pycache__','node_modules','.cache','.pytest_cache','.mypy_cache','.ruff_cache'}
LABELS = {'active':'В работе','question':'Нужен ответ','decision':'Ждём решение по макету',
          'accept':'Ждём приёмку примера','draft':'Черновик для ответственного',
          'done':'Локальная работа завершена','closed':'Карточка закрыта'}
ROUTES = data('workflows/routes.json')


def clean(value, n=3, limit=800):
    v=' '.join(value.split())
    require(n <= len(v) <= limit, f'нужен текст от {n} до {limit} символов')
    require(not re.search(r'(?i)(://\S+:\S+@|-----BEGIN|Bearer\s|sk-[a-z\d-]{12}|(?:api[_-]?key|password|token|secret|пароль|ключ)\s*[=:]\s*\S+|[\w.+-]+@[\w.-]+\.[A-z]{2,})',v),
            'уберите реквизиты, контакты и секреты')
    return v


def recommend(text):
    for key,pattern in [
      ('failure',r'таймаут|завис|сбой|ошибк|не работа|пропал|недоступ'),
      ('access',r'доступ|выд[а]й роль|отзов|уволил'),
      ('rollback',r'откат|верни верси'),
      ('release',r'выпуст|опублик|продак'),
      ('retire',r'закр[оы].*сервис|снять с эксп|отключи сервис'),
      ('stage',r'стенд|дай ссылк'),
      ('accept',r'при[её]мк|принимаю сборку'),
      ('resume',r'продолж|возобнов'),
      ('help',r'как (работ|откр|польз|загруз|посмотр|скач)|научи|подскажи'),
      ('data',r'новый источник|новое поле|интеграци|новый api'),
      ('change',r'добав|измени|доработ|поменя|исправ|колонк')]:
        if re.search(pattern,text.lower()):return key
    return 'new'


def stamp():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')


def snapshot():
    out=hashlib.sha256()
    count=0
    size=0
    for root, dirs, names in os.walk(ROOT, onerror=lambda e: (_ for _ in ()).throw(e)):
        dirs[:]=sorted(d for d in dirs if d not in IGNORED)
        for d in dirs:require(not (Path(root)/d).is_symlink(),'ссылка на каталог внутри проекта')
        for n in sorted(names):
            p=Path(root)/n
            if n.startswith('.env') or (p.suffix not in WATCH and n not in ('Makefile','VERSION','Dockerfile')):continue
            key=p.relative_to(ROOT).as_posix()
            require(not p.is_symlink() and p.is_file(), 'необычный файл '+key)
            count+=1
            size+=p.stat().st_size
            require(count<=5000 and size<=64_000_000,'слишком большой проект для локальной сверки')
            out.update(key.encode()+b'\0'+hashlib.sha256(p.read_bytes()).digest())
    return out.hexdigest()


def write(file,obj):
    require(not file.is_symlink(),'отказ записи по ссылке')
    with tempfile.NamedTemporaryFile('w',encoding='utf-8',dir=STORE,delete=False) as f:
        json.dump(obj,f,ensure_ascii=False,indent=2)
        f.write('\n')
        f.flush()
        os.fsync(f.fileno())
    Path(f.name).replace(file)


def ticket(s,snap):
    return s['id']+'/r'+str(s['attempt'])+'/'+snap[:12]


def proof(name,token=None):
    require(re.fullmatch(r'[A-Za-z0-9_-]{1,64}\.md',name or ''),'нужен файл подтверждения --proof NAME.md')
    f=path('.inventmed-local/proof/'+name)
    require(f.is_file() and f.stat().st_nlink==1 and 60<=f.stat().st_size<=200000,'нужно отдельное подтверждение в .inventmed-local/proof')
    text=f.read_text(encoding='utf-8')
    for key in ['Версия','Действие','Ожидалось','Получено','Статус']:
        fields=re.findall(r'(?m)^'+key+r':[ \t]*([^\r\n]*)$',text)
        require(len(fields)==1 and len(fields[0].strip())>=3,'в подтверждении нужно поле '+key)
        if key=='Версия' and token:
            require(fields[0].strip()==token,'нужен текущий код подтверждения из status')
        if key=='Статус':
            require(fields[0].strip()=='подтверждено','свидетельство не подтверждено')
    require('впишите фактический' not in text.lower(),'замените образец наблюдением')
    return hashlib.sha256(f.read_bytes()).hexdigest()


def current(s):
    i=s['index']
    plan=ROUTES[s['route']]['steps']
    require(isinstance(i,int) and 0<=i<=len(plan),'повреждён этап')
    return plan[i] if i<len(plan) else ''


def event(s,kind,text,**meta):
    require(len(s['events'])<400,'журнал заполнен, нужна передача')
    s['events'].append(dict(time=stamp(),kind=kind,text=text,**meta))


def drift(s,snap):
    if s.get('design') and s['design']!=snap:return 'Макет изменился. Покажите новую редакцию.'
    if s['fixed'] and s['fixed']!=snap:return 'Файлы проекта изменились после проверки.'
    for name,h in s['proofs'].items():
        try:
            if proof(name)!=h:return 'Изменилось подтверждение '+name
        except (ValueError,OSError):return 'Нет действительного подтверждения '+name
    return ''


def show(s,mode):
    snap=snapshot()
    changed=drift(s,snap)
    print(f"{s['id']} · {s['route']} · {LABELS[s['state']]} · профиль {s['profile']}")
    print('Задача –',s['goal'])
    print('Автор работы –',s['author'])
    print('Код подтверждения –',ticket(s,snap))
    if s['limit'] is not None:print('Внесено в расчёт',s['spent'],'из',s['limit'],'коп. Реальное списание не проверяется.')
    if mode=='history':
        for e in s['events']:print(e['time'],e['kind'],e['text'])
    else:
        for e in s['events'][-30:]:
            if e['kind'] in ('answer','approve','revise','route','recheck'):print('Решение –',e['text'])
        if s['events']:print('Последняя запись –',s['events'][-1]['text'])
    if changed:
        print('Нужна повторная проверка.',changed,'После сверки используйте recheck или revise.')
    elif s['state']=='active':
        step=current(s)
        print('Следующий шаг –',step,'·',f'skills/{step}/SKILL.md')
        print(ROUTES[s['route']]['stop'])
    elif s['state']=='question':print('Уточнить –',s['question'])
    elif s['state'] in ('decision','accept'):print('Следующий шаг – дождаться явного решения владельца. Записать approve или revise.')
    elif s['state']=='draft':print('Следующий шаг – передать черновик оператору по принятому регламенту. Заявка не отправлена.')
    if mode=='handoff':
        print('Редакция проверенных файлов –',s.get('fixed') or 'проверка не выполнена')
        print('Свидетельства –',', '.join(s['proofs']) or 'нет')
        print('Сверить SERVICE.md, настройки и местные правки. Не переносить успех между версиями.')
    print('Записи локальные. Полномочия, внешние операции и выпуск не подтверждены.')


def advance(s):
    s['index']+=1
    s['state']='active' if current(s) else 'done'


def act(s,a,ver):
    op=a.op
    if op=='start':
        goal=clean(a.goal,8)
        author=clean(a.author,2,60)
        route=a.route or recommend(goal)
        require(a.limit is None or a.limit>=0,'неверный лимит')
        if s:
            require(s['state']=='closed','есть текущая задача. Откройте status')
            require(re.fullmatch(r'IM-[a-f0-9]{12}',s['id']),'некорректный номер')
            archive=path('.inventmed-local/'+s['id']+'.json')
            if archive.exists():
                require(json.loads(read(archive.relative_to(ROOT)))==s,'конфликт архива')
            else:write(archive,s)
        s=dict(id='IM-'+uuid.uuid4().hex[:12],goal=goal,author=author,attempt=1,profile=ver,route=route,index=0,
               events=[],proofs={},state='active',fixed='',question='',design='',limit=a.limit,spent=0)
        event(s,'start','Начало локальной работы. Маршрут '+route)
        return s
    require(s,'сначала start')
    require(s['profile']==ver or op=='revise','профиль изменён, требуется сверка и revise')
    if op=='revise':s['profile']=ver
    require(s['state']!='closed','карточка закрыта')
    if op=='close':
        require(s['state'] in ('draft','done'),'активную задачу закрывать нельзя')
        event(s,'close',clean(a.note,8))
        s['state']='closed'
    elif op in ('switch','revise','recheck'):
        if op=='switch':
            require(a.route in ROUTES,'неверный маршрут')
            s['route']=a.route
        steps=ROUTES[s['route']]['steps']
        idx=0
        if op=='recheck':
            require('run-tests' in steps and s['fixed'],'нет зафиксированной проверки')
            idx=steps.index('run-tests')
        s['attempt']+=1
        s.update(index=idx,state='active',question='',proofs={},fixed='',design='')
        event(s,'recheck' if op=='recheck' else ('route' if op=='switch' else 'revise'),s['route']+' – '+clean(a.note,8))
    elif op=='cost':
        require(0<a.amount<=10**10,'сумма должна быть положительной')
        require(s['limit'] is None or s['spent']+a.amount<=s['limit'],'превышен согласованный лимит')
        s['spent']+=a.amount
        event(s,'cost',str(a.amount)+' коп. – '+clean(a.note))
    else:
        snap=snapshot()
        require(not drift(s,snap),'устарели подтверждения. Нужна повторная проверка')
        if op=='ask':
            require(s['state']=='active','сейчас уже ожидается решение или задача завершена')
            q=clean(a.note,6)
            require(q.endswith('?') and q.count('?')==1,'задайте один вопрос')
            s.update(state='question',question=q)
            event(s,'ask',q)
        elif op=='answer':
            require(s['state']=='question','нет открытого вопроса')
            event(s,'answer',s['question']+' – '+clean(a.note,1))
            s.update(state='active',question='')
        elif op=='approve':
            require(s['state'] in ('decision','accept'),'нет ожидающего согласования')
            event(s,'approve',clean(a.by,2,60)+' · '+current(s)+' – '+clean(a.note,6))
            s['design']=''
            advance(s)
        elif op=='step':
            require(s['state']=='active' and a.skill==current(s),'пропуск этапа. Сначала status')
            step=a.skill
            note=clean(a.note,12)
            extra={}
            if step in EVIDENCE or a.proof:
                require(a.proof,'нужен файл подтверждения --proof NAME.md')
                require(all(e.get('proof')!=a.proof for e in s['events']),'подтверждение уже использовано')
                h=proof(a.proof,ticket(s,snap))
                require(all(e.get('sha256')!=h for e in s['events']),'подтверждение уже использовано')
                s['proofs'][a.proof]=h
                extra.update(proof=a.proof,sha256=h)
            if step=='review-service':
                who=clean(a.by or '',2,60)
                require(who.casefold()!=s['author'].casefold(),'нужен другой проверяющий')
                extra['reviewer']=who
            if step=='run-tests' or step=='accept-service' or step in ('request-environment','release-service'):
                assist.complete()
                s['fixed']=snap
                extra['snapshot']=snap
            event(s,step,note,**extra)
            if step in BLOCKED:s['state']='draft'
            elif step in DESIGN:s.update(state='decision',design=snap)
            elif step=='accept-service':s['state']='accept'
            else:advance(s)
        else:raise ValueError('неизвестное действие')
    return s


def main():
    c=argparse.ArgumentParser(description=__doc__)
    sub=c.add_subparsers(dest='op',required=True)
    for op in ('status','handoff','history'):sub.add_parser(op)
    sub.add_parser('suggest').add_argument('goal')
    p=sub.add_parser('start')
    p.add_argument('goal')
    p.add_argument('--route',choices=list(ROUTES))
    p.add_argument('--author',required=True)
    p.add_argument('--limit',type=int,help='локальный бюджет в копейках')
    for op in ('ask','answer','approve','switch','revise','recheck','step','cost','close'):
        p=sub.add_parser(op)
        if op=='switch':p.add_argument('route',choices=list(ROUTES))
        if op=='cost':p.add_argument('amount',type=int)
        if op=='step':
            p.add_argument('skill')
            p.add_argument('--proof')
        p.add_argument('note')
        if op in ('step','approve'):p.add_argument('--by',required=op=='approve')
    a=c.parse_args()
    ver=assist.preflight()
    if a.op=='suggest':
        candidate=recommend(clean(a.goal))
        print('Подсказка –',candidate,ROUTES[candidate]['when'])
        return
    path('.inventmed-local/task.json')
    path('.inventmed-local/proof')
    def load():
        return json.loads(read('.inventmed-local/task.json')) if JOURNAL.exists() else None
    if a.op in READ:
        s=load()
        if not s:
            print('Задачи нет. Восстановите контекст из паспорта или начните новую.')
        else:show(s,a.op)
        return
    STORE.mkdir(mode=0o700,exist_ok=True)
    ignore=path('.inventmed-local/.gitignore')
    if not ignore.exists():
        with ignore.open('x',encoding='utf-8') as f:f.write('*\n')
    require(ignore.read_text().strip()=='*','проверьте исключение локальной памяти из Git')
    (STORE/'proof').mkdir(mode=0o700,exist_ok=True)
    lock=STORE/'write.lock'
    try:lock.mkdir()
    except FileExistsError:raise ValueError('идёт запись или осталась блокировка. Сверьте состояние до повтора')
    try:
        result=act(load(),a,ver)
        write(JOURNAL,result)
    finally:lock.rmdir()
    show(result,'status')


if __name__=='__main__':
    try:main()
    except (OSError,ValueError,KeyError,TypeError,IndexError,AttributeError,RecursionError,subprocess.TimeoutExpired) as e:
        sys.exit('СТОП – '+str(e))
