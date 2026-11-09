"""Bot REST transport. No Discord desktop client or user-account token needed."""
from __future__ import annotations
import json
import hashlib
import mimetypes
import socket
import time
import threading
import urllib.error
import urllib.request
from urllib.parse import urlparse
import uuid
from pathlib import Path
from PySide6.QtCore import QThread, Signal

API = 'https://discord.com/api/v10'
CDN_HEADERS = {
    'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 FrameDock/2.11',
    'Accept': 'image/*,*/*;q=0.8',
}
CDN_HOSTS = {'cdn.discordapp.com', 'media.discordapp.net'}

class _CDNRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        parsed = urlparse(newurl)
        if parsed.scheme != 'https' or parsed.hostname not in CDN_HOSTS:
            raise urllib.error.HTTPError(newurl, 403, 'Forbidden redirect', headers, fp)
        return super().redirect_request(request, fp, code, msg, headers, newurl)

def cdn_open(url, timeout=30):
    parsed = urlparse(url)
    if parsed.scheme != 'https' or parsed.hostname not in CDN_HOSTS:
        raise ValueError('Недопустимый адрес изображения.')
    opener = urllib.request.build_opener(_CDNRedirect)
    return opener.open(urllib.request.Request(url, headers=CDN_HEADERS), timeout=timeout)
class ImportCancelled(Exception):
    pass

class DiscordError(Exception):
    def __init__(self, message, code=0, retry_after=0, uncertain=False):
        super().__init__(message)
        self.code, self.retry_after, self.uncertain = code, retry_after, uncertain

class Discord:
    def __init__(self, token): self.token = token
    def request(self, route, method='GET', data=None, content_type=None):
        headers = {'Authorization':'Bot '+self.token, 'User-Agent':'FrameDock/1.0 (personal desktop bot)'}
        if isinstance(data, dict):
            data = json.dumps(data).encode(); content_type='application/json'
        if content_type: headers['Content-Type'] = content_type
        request = urllib.request.Request(API+route, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=25) as response:
                body = response.read()
                return json.loads(body) if body else None
        except urllib.error.HTTPError as e:
            try: body = json.loads(e.read())
            except (ValueError, OSError): body = {}
            if e.code == 429:
                raise DiscordError('Discord просит подождать.',429,float(body.get('retry_after',5))) from None
            labels={401:'Токен бота недействителен.',403:'У бота нет прав на этот канал.',404:'Канал или сообщение не найдены.',413:'Файл превышает лимит Discord.'}
            text=labels.get(e.code, 'Ошибка Discord: '+str(e.code))
            raise DiscordError(text, e.code, uncertain=(method=='POST' and e.code>=500)) from None
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            reason = getattr(e, 'reason', e)
            before_connect = isinstance(reason, (socket.gaierror, ConnectionRefusedError)) or getattr(reason,'errno',None) in (101,113)
            raise DiscordError('Нет соединения с Discord.' if before_connect else 'Соединение прервано. Проверим доставку.',
                               retry_after=30, uncertain=(method=='POST' and not before_connect)) from None
    def channels(self, category_id):
        category = self.request('/channels/'+str(category_id))
        if category.get('type') != 4: raise DiscordError('Нужен ID категории сервера Discord.')
        guild_id = str(category.get('guild_id', ''))
        channels = self.request('/guilds/'+category['guild_id']+'/channels')
        return [{'id':c['id'],'name':c['name'],'guild_id':guild_id} for c in sorted(channels,key=lambda c:c.get('position',0))
                if c.get('parent_id')==str(category_id) and c['type'] in (0,5)]
    def import_category(self, config, library, category_id, progress=None, cancelled=None):
        """Import every image attachment in the category into local collections.

        Channel names become collections, and each attachment is stored once
        under ~/Pictures/FrameDock/Discord/<channel>/.  Existing imports are
        detected by the Discord attachment id, so the operation is resumable.
        """
        import re
        from datetime import datetime
        from urllib.parse import urlparse
        from PySide6.QtGui import QImageReader
        from .core import COLLECTION_COLORS, IMAGE_EXT

        channels = self.channels(category_id)
        started = time.monotonic()
        total = len(channels)
        result = {'channels': total, 'messages': 0, 'imported': 0, 'skipped': 0,
                  'collections': 0, 'errors': [], 'cancelled': False}
        cancelled = cancelled or (lambda: False)

        def safe_name(value):
            cleaned = re.sub(r'[^\w .-]+', '_', str(value or ''), flags=re.UNICODE).strip(' .')
            return (cleaned or 'channel')[:48]

        def message_time(message):
            try:
                return datetime.fromisoformat(str(message.get('timestamp')).replace('Z', '+00:00')).timestamp()
            except (TypeError, ValueError):
                return time.time()

        def report(index, name):
            if progress:
                progress(index, total, f'{name} · {result["imported"]}')

        for index, channel in enumerate(channels):
            if cancelled():
                result['cancelled'] = True
                break
            channel_name = str(channel['name'])[:48]
            collection_id = library.ensure_collection(channel_name, COLLECTION_COLORS[index % len(COLLECTION_COLORS)])
            result['collections'] += 1
            folder = config.captures / 'Discord' / safe_name(channel_name)
            folder.mkdir(parents=True, exist_ok=True)
            report(index, channel['name'])
            before = None
            retries = 0
            while True:
                if cancelled():
                    result['cancelled'] = True
                    break
                route = f'/channels/{channel["id"]}/messages?limit=100'
                if before:
                    route += '&before=' + before
                try:
                    messages = self.request(route)
                    retries = 0
                except DiscordError as error:
                    if error.code == 429 and retries < 5:
                        retries += 1
                        time.sleep(max(1.0, float(error.retry_after or 1)))
                        continue
                    result['errors'].append(f'{channel["name"]}: {error}')
                    break
                except Exception as error:
                    result['errors'].append(f'{channel["name"]}: {error}')
                    break
                if not messages:
                    break
                result['messages'] += len(messages)
                for message in messages:
                    if cancelled():
                        result['cancelled'] = True
                        break
                    created = message_time(message)
                    guild_id = str(channel.get('guild_id') or '')
                    message_url = (f'https://discord.com/channels/{guild_id}/{channel["id"]}/{message.get("id")}'
                                   if guild_id and message.get('id') else '')
                    candidates = []
                    for attachment in message.get('attachments', []):
                        extension = Path(attachment.get('filename', '')).suffix.lower()
                        if extension not in IMAGE_EXT:
                            continue
                        if int(attachment.get('size', 0) or 0) > 100 * 1024 * 1024:
                            continue
                        candidates.append((str(attachment.get('url') or ''),
                                           'discord:' + str(attachment.get('id', '')),
                                           str(attachment.get('id', '')) + extension))
                    seen_embeds = set()
                    for embed in message.get('embeds', []):
                        url = str((embed.get('image') or {}).get('url') or (embed.get('thumbnail') or {}).get('url') or '')
                        if not url or url in seen_embeds:
                            continue
                        seen_embeds.add(url)
                        parsed_path = urlparse(url).path
                        extension = Path(parsed_path).suffix.lower()
                        if extension not in IMAGE_EXT:
                            extension = '.png'
                        digest = hashlib.sha1(parsed_path.encode('utf-8')).hexdigest()
                        candidates.append((url, 'discord-embed:' + digest, digest[:16] + extension))
                    for url, origin, filename in candidates:
                        with library.connect() as db:
                            existing = db.execute('SELECT id,collection_id,source_url FROM images WHERE origin=?', (origin,)).fetchone()
                        if existing:
                            if collection_id and not (existing['collection_id'] or ''):
                                library.set_collection([existing['id']], collection_id)
                            if message_url and not (existing['source_url'] or ''):
                                library.update(existing['id'], source_url=message_url)
                            result['skipped'] += 1
                            continue
                        parsed = urlparse(url)
                        if parsed.scheme != 'https' or parsed.hostname not in {'cdn.discordapp.com', 'media.discordapp.net'}:
                            continue
                        target = folder / filename
                        temporary = target.with_name('.' + target.name + '.part')
                        try:
                            with cdn_open(url, timeout=30) as response, temporary.open('wb') as handle:
                                written = 0
                                while chunk := response.read(65536):
                                    if cancelled():
                                        raise ImportCancelled()
                                    written += len(chunk)
                                    if written > 100 * 1024 * 1024:
                                        raise OSError('Файл больше 100 МБ.')
                                    handle.write(chunk)
                            reader = QImageReader(str(temporary))
                            size = reader.size()
                            if not reader.canRead() or (size.isValid() and size.width() * size.height() > 64_000_000):
                                temporary.unlink(missing_ok=True)
                                continue
                            temporary.replace(target)
                            item_id = library.add(target, 'discord', 'archived', origin, created)
                            library.set_collection([item_id], collection_id)
                            if message_url:
                                library.update(item_id, source_url=message_url)
                            result['imported'] += 1
                        except ImportCancelled:
                            temporary.unlink(missing_ok=True)
                            result['cancelled'] = True
                            break
                        except Exception as error:
                            temporary.unlink(missing_ok=True)
                            result['errors'].append(f'{channel["name"]}: {error}')
                if result['cancelled']:
                    break
                before = str(messages[-1].get('id') or '')
                if not before or len(messages) < 100:
                    break
                report(index, channel['name'])
            report(index + 1, channel['name'])
            if result['cancelled']:
                break
        result['seconds'] = round(time.monotonic() - started, 1)
        return result
    def send_image(self, row):
        path=Path(row['path'])
        # Predictable attachment name doubles as a reconciliation key after a crash.
        name=row['id']+path.suffix.lower()
        payload={'nonce':row['id'][:24], 'enforce_nonce':True, 'allowed_mentions':{'parse':[]},
                 'attachments':[{'id':0,'filename':name}],
                 'embeds':[{'color':0xB7ED86,'image':{'url':'attachment://'+name}}]}
        if row['title']: payload['embeds'][0]['title']=row['title'][:256]
        if row['description']: payload['embeds'][0]['description']=row['description'][:4096]
        boundary='FrameDock'+uuid.uuid4().hex
        data=(f'--{boundary}\r\nContent-Disposition: form-data; name="payload_json"\r\nContent-Type: application/json\r\n\r\n'.encode()
              +json.dumps(payload).encode()+f'\r\n--{boundary}\r\nContent-Disposition: form-data; name="files[0]"; filename="{name}"\r\nContent-Type: {mimetypes.guess_type(name)[0] or "application/octet-stream"}\r\n\r\n'.encode()
              +path.read_bytes()+f'\r\n--{boundary}--\r\n'.encode())
        return self.request('/channels/'+row['channel']+'/messages','POST',data,'multipart/form-data; boundary='+boundary)
    def find_delivery(self,row):
        name=row['id']+Path(row['path']).suffix.lower()
        for message in self.request('/channels/'+row['channel']+'/messages?limit=100'):
            if str(message.get('nonce',''))==row['id'][:24] or any(a['filename']==name for a in message.get('attachments',[])):
                return message['id']
        return None

class DiscordImportWorker(QThread):
    progress=Signal(int,int,str)
    done=Signal(dict)
    failed=Signal(str)
    def __init__(self,token,category_id,config,library):
        super().__init__();self.token=token;self.category_id=category_id;self.config=config;self.library=library;self.cancelled=False
    def stop(self):
        self.cancelled=True
    def run(self):
        try:
            client=Discord(self.token)
            result=client.import_category(self.config,self.library,self.category_id,
                progress=lambda done,total,label:self.progress.emit(done,total,label),
                cancelled=lambda:self.cancelled)
            self.done.emit(result)
        except Exception as error:
            self.failed.emit(str(error) or 'Не удалось импортировать каналы.')

class NetworkWorker(QThread):
    changed=Signal()
    status=Signal(str)
    delivered=Signal(str)
    def __init__(self, config, library):
        super().__init__(); self.config=config; self.library=library; self.running=True
        self.last_hub=0; self.last_check=0; self.blocked_until=0; self.event=threading.Event(); self.last_status=None
    def stop(self):
        self.running=False; self.event.set()
    def wake(self,reset_cooldown=False):
        if reset_cooldown:self.blocked_until=0
        self.event.set()
    def _set_status(self,text):
        if text!=self.last_status:
            self.last_status=text; self.status.emit(text)
    def run(self):
        self.library.recover()
        while self.running:
            try:
                token=self.config.token()
                if not token:
                    self._set_status('Discord не подключён')
                elif time.time() >= self.blocked_until:
                    client=Discord(token)
                    self._set_status('Discord подключён')
                    self.send_next(client)
                    if time.time()-self.last_check>45:
                        self.reconcile(client); self.last_check=time.time()
                    if self.config.get('hub_enabled') and time.time()-self.last_hub>30:
                        self.last_hub=time.time(); self.sync_hub(client)
            except DiscordError as e:
                self._set_status(str(e))
                self.blocked_until=time.time()+max(e.retry_after,30)
            except Exception:
                # Never log credentials, URLs containing secrets, or HTTP request headers.
                self._set_status('Ошибка фоновой обработки. Подробности — у снимка в очереди.')
            if not self.running:return
            self.event.wait(3)
            self.event.clear()
    def send_next(self,client):
        row=self.library.claim()
        if not row: return
        self.changed.emit(); self._set_status('Отправляю снимок…')
        try:
            path=Path(row['path'])
            if not path.exists(): raise DiscordError('Исходный файл не найден.',404)
            if path.stat().st_size>100*1024*1024: raise DiscordError('Файл больше 100 МБ. Уменьши изображение перед отправкой.',413)
            result=client.send_image(row)
            self.library.update(row['id'],status='sent',message_id=result['id'],error='')
            self._set_status('Отправлено в Discord'); self.delivered.emit(row['name'])
        except DiscordError as e:
            if e.uncertain: status='uncertain'
            elif e.code==429 or e.code==0: status='queued'
            else: status='failed'
            delay=max(e.retry_after, min(300, 15*2**min(row['attempts'],4)))
            self.library.update(row['id'],status=status,error=str(e),retry_at=time.time()+delay)
            self._set_status(str(e))
            if status=='queued': self.blocked_until=time.time()+delay
        except Exception:
            self.library.update(row['id'],status='uncertain',error='Не удалось подтвердить отправку. Проверка доставки выполняется автоматически.')
        finally:
            self.changed.emit()
            self.event.set()
    def reconcile(self,client):
        # No blind retries after an ambiguous POST: this avoids accidental duplicates.
        for row in self.library.rows('uncertain'):
            message_id=client.find_delivery(row)
            if message_id:
                self.library.update(row['id'],status='sent',message_id=message_id,error='')
                self.changed.emit()
    def sync_hub(self,client):
        hub=str(self.config.get('hub_id','')).strip()
        if not hub.isdigit(): return
        key='hub_cursor:'+hub
        after=self.library.meta(key)
        route='/channels/'+hub+'/messages?limit=100'+('&after='+after if after else '')
        messages=client.request(route)
        from PySide6.QtGui import QImageReader
        for message in sorted(messages,key=lambda x:int(x['id'])):
            # Own outgoing screenshots must not circulate back into the inbox.
            if not message.get('author',{}).get('bot'):
                for attachment in message.get('attachments',[]):
                    ext=Path(attachment['filename']).suffix.lower()
                    if ext not in {'.png','.jpg','.jpeg','.webp'}: continue
                    if attachment.get('size',0)>100*1024*1024: continue
                    origin='discord:'+attachment['id']
                    with self.library.connect() as db:
                        if db.execute('SELECT 1 FROM images WHERE origin=?',(origin,)).fetchone(): continue
                    url=attachment['url']
                    from urllib.parse import urlparse
                    parsed=urlparse(url)
                    if parsed.scheme!='https' or parsed.hostname not in {'cdn.discordapp.com','media.discordapp.net'}: continue
                    target=self.config.captures/'Hub'/(attachment['id']+ext)
                    target.parent.mkdir(parents=True,exist_ok=True)
                    temp=target.with_suffix('.part')
                    # CDN requests intentionally contain no bot Authorization header.
                    with cdn_open(url,timeout=30) as response, temp.open('wb') as f:
                        total=0
                        while chunk:=response.read(65536):
                            total+=len(chunk)
                            if total>100*1024*1024: raise OSError('Attachment too large')
                            f.write(chunk)
                    if not QImageReader(str(temp)).canRead():
                        temp.unlink(missing_ok=True); continue
                    temp.replace(target)
                    self.library.add(target,'hub',origin=origin)
                    self.changed.emit()
            self.library.set_meta(key,message['id'])
        self._set_status('Discord подключён · хаб синхронизирован')
