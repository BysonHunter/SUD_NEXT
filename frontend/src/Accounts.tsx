import {useEffect,useState} from 'react';
import type {FormEvent,ReactNode} from 'react';
import {api,post} from './api';
import Brand from './Brand';

export interface Account {username:string;admin:boolean;email?:string;disabled?:boolean;reset_required?:boolean;study_count?:number;deletion_pending?:number;local_profile?:boolean}
const resetToken=new URLSearchParams(location.hash.slice(1)).get('reset');
if(resetToken) history.replaceState(null,'',location.pathname+location.search);

export function AccountGate({children}:{children:(user:Account,logout:()=>Promise<void>)=>ReactNode}){
 const [theme,setTheme]=useState(()=>localStorage.getItem('sudnext.theme')==='dark'?'dark':'light');
 const [account,setAccount]=useState<Account|null>(null);
 const [token,setToken]=useState(resetToken||'');
 const [page,setPage]=useState(resetToken?'reset':'login');
 const [message,setMessage]=useState('');
 const [working,setWorking]=useState(false);
 useEffect(()=>{
  const changed=(event:Event)=>{const value=(event as CustomEvent<{theme?:string}>).detail;
   if(value?.theme==='light'||value?.theme==='dark'){setTheme(value.theme);document.documentElement.dataset.theme=value.theme}
  };
  window.addEventListener('sudnext:preferences',changed);
  return()=>window.removeEventListener('sudnext:preferences',changed);
 },[]);
 useEffect(()=>{
  let acceptAccount=!resetToken;
  const openReset=()=>{
   const value=new URLSearchParams(location.hash.slice(1)).get('reset');
   if(!value)return;
   acceptAccount=false;
   history.replaceState(null,'',location.pathname+location.search);
   setTheme(localStorage.getItem('sudnext.theme')==='dark'?'dark':'light');setAccount(null);setToken(value);setPage('reset');setMessage('');
  };
  if(acceptAccount)void api<Account>('/me').then(value=>{if(acceptAccount)setAccount(value)}).catch(()=>{});
  window.addEventListener('hashchange',openReset);
  return()=>{acceptAccount=false;window.removeEventListener('hashchange',openReset)};
 },[]);
 async function submit(event:FormEvent<HTMLFormElement>){
  event.preventDefault();
  const data=new FormData(event.currentTarget);
  setWorking(true);setMessage('');
  try{
   const username=String(data.get('username')||'');
   const email=String(data.get('email')||'');
   const password=String(data.get('password')||'');
   if(page==='login'){
    const response=await post<Account&{requires_password_change?:boolean;reset_token?:string}>('/login',{username,password});
    if(response.requires_password_change){setToken(response.reset_token!);setPage('reset');setMessage('Администратор сбросил пароль. Установите новый пароль.')}else setAccount(response);
   }
   if(page==='register'){
    await post('/register',{username,email,password,consent:data.has('consent')});
    setPage('login');setMessage('Учётная запись создана. Войдите с новым паролем.');
   }
   if(page==='forgot')setMessage((await post<{message:string}>('/password/forgot',{email})).message);
   if(page==='reset'){
    if(password!==String(data.get('confirmation')||''))throw new Error('Пароли не совпадают.');
    await post('/password/reset',{token,password});
    setToken('');
    setPage('login');setMessage('Пароль установлен. Войдите в систему.');
   }
  }catch(error){setMessage(String(error))}finally{setWorking(false)}
 }
 if(account)return children(account,async()=>{await post('/logout',{});setTheme(localStorage.getItem('sudnext.theme')==='dark'?'dark':'light');setAccount(null);setPage('login')});
 const title={login:'Вход в SUD Next',register:'Регистрация',forgot:'Восстановление пароля',reset:'Новый пароль'}[page];
 return <main className="account-page"><form className="account-card" key={page} onSubmit={e=>void submit(e)}>
  <button className="auth-theme" type="button" onClick={()=>{const next=document.documentElement.dataset.theme==='dark'?'light':'dark';setTheme(next);document.documentElement.dataset.theme=next;localStorage.setItem('sudnext.theme',next)}}>{theme==='dark'?'☼ Светлая тема':'☾ Тёмная тема'}</button>
  <Brand/>
  <h1>{title}</h1>
  {page==='forgot'&&<p>Укажите email вашей учётной записи. Мы отправим одноразовую ссылку для установки нового пароля; она действует 30 минут.</p>}
  {(page==='login'||page==='register')&&<label>Логин<input name="username" autoComplete="username" required maxLength={40}/></label>}
  {(page==='register'||page==='forgot')&&<label>Email<input type="email" name="email" autoComplete="email" required/></label>}
  {page!=='forgot'&&<label>Пароль<input type="password" name="password" required minLength={page==='login'?undefined:12} maxLength={128} autoComplete={page==='login'?'current-password':'new-password'}/></label>}
  {page==='reset'&&<label>Повторите новый пароль<input type="password" name="confirmation" required minLength={12} maxLength={128} autoComplete="new-password"/></label>}
  {page==='register'&&<label className="consent"><input type="checkbox" name="consent" required/>Согласен на обработку логина и email для работы учётной записи.</label>}
  {message&&<p role="status">{message}</p>}
  <button className="primary" disabled={working}>{page==='login'?'Войти':page==='forgot'?'Запросить ссылку':'Сохранить'}</button>
  <div className="account-links">{page==='login'?<><button type="button" onClick={()=>{setPage('register');setMessage('')}}>Регистрация</button><button type="button" onClick={()=>{setPage('forgot');setMessage('')}}>Забыли пароль?</button></>:<button type="button" onClick={()=>{setPage('login');setMessage('')}}>Вернуться ко входу</button>}</div>
 </form></main>;
}

export function AccountPanel({user,logout,close}:{user:Account;logout:()=>Promise<void>;close:()=>void}){
 const [users,setUsers]=useState<Account[]>([]);
 const [message,setMessage]=useState('');
 const [link,setLink]=useState('');
 const refresh=async()=>{if(user.admin)setUsers(await api<Account[]>('/admin/users'))};
 useEffect(()=>{void refresh().catch(e=>setMessage(String(e)))},[user.username]);
 async function action(run:()=>Promise<unknown>){setMessage('');setLink('');try{await run();await refresh()}catch(error){setMessage(String(error))}}
 const address=(name:string)=>'/admin/users/'+encodeURIComponent(name);
 return <div className="modal-backdrop"><section className="laser-modal accounts-panel" role="dialog" aria-modal="true" aria-label="Управление учётными записями">
  <header><h2>{user.username}{user.admin?' · администратор':''}</h2><button aria-label="Закрыть" onClick={close}>×</button></header>
  {user.local_profile?<p>Локальный настольный профиль. Доступ предоставляется запуском приложения в вашей учётной записи Windows.</p>:<form onSubmit={e=>{e.preventDefault();const data=new FormData(e.currentTarget);void action(async()=>{await post('/me/password',{current:data.get('current'),password:data.get('password')});await logout()})}}>
   <label>Текущий пароль<input type="password" name="current" required autoComplete="current-password"/></label>
   <label>Новый пароль<input type="password" name="password" minLength={12} maxLength={128} required autoComplete="new-password"/></label>
   <button>Сменить пароль</button>
  </form>}
  {user.admin&&<><h3>Пользователи</h3>
   <form onSubmit={e=>{e.preventDefault();const form=e.currentTarget;const data=new FormData(form);void action(async()=>{await post('/admin/users',{username:data.get('username'),email:data.get('email'),password:data.get('password'),consent:false});form.reset()})}}>
    <label>Логин<input name="username" required/></label><label>Email<input type="email" name="email" required/></label>
    <label>Пароль<input type="password" name="password" minLength={12} maxLength={128} required autoComplete="new-password"/></label><button>Создать пользователя</button>
   </form>
   {users.map(u=><div key={u.username} className="account-user">
    <strong>{u.username}</strong><span>{u.email||'Email не задан'} · исследований: {u.study_count||0}{u.deletion_pending?' · удаление не завершено':u.disabled?' · отключён':''}{u.reset_required?' · требуется новый пароль':''}</span>
    <button onClick={()=>{const email=window.prompt('Новый email',u.email||'');if(email)void action(()=>api(address(u.username)+'/email',{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify({email})}))}}>Изменить email</button>
    {!u.admin&&!u.disabled&&<><button onClick={()=>void action(async()=>{const data=await post<{reset_path:string}>(address(u.username)+'/reset-password',{});setLink(location.origin+data.reset_path)})}>Сбросить пароль</button>
    </>}
    {!u.admin&&<button className="danger-action" onClick={()=>{if(window.prompt('Безвозвратно удалить аккаунт и все его исследования, ZIP, отчёты и незавершённые загрузки? Введите логин для подтверждения:')===u.username)void action(()=>api(address(u.username),{method:'DELETE',headers:{'X-Confirm-Delete':u.username}}))}}>Удалить полностью</button>}
   </div>)}
  </>}
  {link&&<label>Одноразовая ссылка<input readOnly value={link} onFocus={e=>e.target.select()}/></label>}
  {message&&<p role="status">{message}</p>}
 </section></div>;
}
