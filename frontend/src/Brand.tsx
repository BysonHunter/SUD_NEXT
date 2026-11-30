import './branding.css';

export default function Brand({className=''}:{className?:string}){
 return <a className={`brand ${className}`} href="/" aria-label="SUD Next">
  <img src="/branding/logo.png" width={2172} height={724}
   alt="SUD NEXT — Smart Urology Decision. КФУ. Фонд содействия инновациям."/>
 </a>;
}
