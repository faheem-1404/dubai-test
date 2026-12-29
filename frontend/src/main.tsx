import React,{useState,useEffect} from 'react'
import {createRoot} from 'react-dom/client'
import {Layers,Folder,Archive,House,Files,ListChecks,Route,GitBranch,SquareCheck,History,Printer,Settings,Menu,BookOpen,Languages} from 'lucide-react'
import {Project} from './Project'
import {ProjectLibrary} from './features/ProjectLibrary'
import {PlainEnglishBanner} from './components/PlainEnglishGuide'
import {LangProvider,useLang} from './i18n'
import './product.css'
const pages = [
 ['overview','Overview',House],['workspace','Drawings',Files],['dna','Requirements',ListChecks],
 ['impact','Impact analysis',Route],['alternatives','Alternatives',GitBranch],['coordination','Issues',SquareCheck],
 ['memory','History',History],['report','Reports',Printer],['settings','Settings',Settings]
] as const
class Boundary extends React.Component<React.PropsWithChildren,{failed:boolean}>{
 state={failed:false}
 static getDerivedStateFromError(){return {failed:true}}
 render(){return this.state.failed?<section role="alert"><h2>Unable to display this view</h2><button className="pl-btn" onClick={()=>location.reload()}>Reload</button></section>:this.props.children}
}
function App(){
 const {lang,isAr,toggleLang}=useLang()
 const [path,route]=useState(location.hash),[small,toggle]=useState(false)
 const [simpleMode,setSimpleMode]=useState(()=>{try{return localStorage.getItem('plotline.simpleGuide')==='1'}catch{return false}})
 const toggleSimple=()=>{setSimpleMode(v=>{const next=!v;try{localStorage.setItem('plotline.simpleGuide',next?'1':'0')}catch{};return next})}
 useEffect(()=>{const change=()=>{route(location.hash);window.scrollTo(0,0)};window.addEventListener('hashchange',change);return()=>window.removeEventListener('hashchange',change)},[])
 const [,id,tab='overview']=path.split('/')
 const archive=path==='#archive'
 const title=id?pages.find(p=>p[0]===tab)?.[1]:archive?'Archive':'Projects'
 return <div className={'product '+(small?'compact':'')} dir={isAr?'rtl':'ltr'}>
 <aside className="rail"><a href="#projects" className="logo" aria-label="Plotline"><Layers size={30}/><span>Plotline</span></a>
 <nav><a href="#projects" title="Projects" className={!id&&!archive?'active':''}><Folder/><span>Projects</span></a>
 {!id?<a href="#archive" title="Archive" className={archive?'active':''}><Archive/><span>Archive</span></a>:<><hr/>{pages.map(([key,name,Icon])=><a key={key} title={name} className={key===tab?'active':''} href={'#/'+id+'/'+key}><Icon/><span>{name}</span></a>)}</>}
 <hr/>
 <button type="button" title="Simple Guide — Plain English" onClick={toggleSimple} aria-pressed={simpleMode} style={{width:'100%',display:'flex',alignItems:'center',gap:12,padding:12,borderRadius:9,border:'1px solid '+(simpleMode?'#7fb2ff':'#304059'),background:simpleMode?'#234581':'transparent',color:simpleMode?'#fff':'#cfdbec',cursor:'pointer',fontSize:15,fontWeight:600,textAlign:isAr?'right':'left',marginBottom:8}}>
   <BookOpen size={20} style={{flexShrink:0}}/><span>{simpleMode?'Simple Guide: ON':'Simple Guide'}</span>
 </button>
 <button type="button" className="no-translate" title={isAr?'Switch to English':'التبديل إلى العربية (دبي)'} onClick={toggleLang} aria-pressed={isAr} style={{width:'100%',display:'flex',alignItems:'center',gap:12,padding:12,borderRadius:9,border:'1px solid '+(isAr?'#7fb2ff':'#304059'),background:isAr?'#234581':'transparent',color:isAr?'#fff':'#cfdbec',cursor:'pointer',fontSize:15,fontWeight:600,textAlign:isAr?'right':'left'}}>
   <Languages size={20} style={{flexShrink:0}}/><span>{lang==='ar'?'English (EN)':'العربية (دبي)'}</span>
 </button>
 </nav></aside>
 <div className="stage"><header className="crumb"><button aria-label="Toggle navigation" onClick={()=>toggle(!small)}><Menu/></button><a href="#projects">Workspace</a> / <strong>{title}</strong>{id&&tab!=='workspace'&&<a className="pl-btn" style={{marginInlineStart:'auto'}} href={'#/'+id+'/workspace'}>Drawings</a>}</header>
 <main>{simpleMode&&<PlainEnglishBanner tab={id?tab:'projects'} onClose={toggleSimple}/>}<Boundary key={path}>{id?<Project key={id} id={id} tab={tab} setTab={name=>location.hash='/'+id+'/'+name}/>:<ProjectLibrary key={path} archived={archive}/>}</Boundary></main></div></div>
}
createRoot(document.getElementById('root')!).render(<LangProvider><App/></LangProvider>)
