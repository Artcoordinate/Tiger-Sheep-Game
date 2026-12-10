/* Run against a local test server; exercises actual shipped JS, paired inference and live API. */
const fs=require('fs'),vm=require('vm'),assert=require('assert'),path=require('path');
global.window=global;global.location={hash:''};global.history={replaceState(){}};
const storage=new Map();global.localStorage={getItem:k=>storage.get(k)||null,setItem:(k,v)=>storage.set(k,String(v)),removeItem:k=>storage.delete(k)};
const elements={},events={};let shown,hit=-1;
function element(){return {value:'',textContent:'',innerHTML:'',dataset:{},children:[],listeners:{},
 classList:{add(){},remove(){},toggle(){}},addEventListener(k,f){this.listeners[k]=f},appendChild(c){this.children.push(c)},click(){return this.listeners.click?.({})}}}
global.document={getElementById(id){return elements[id]??=(element())},createElement:element,createDocumentFragment:element,
 addEventListener(k,f){(events[k]??=[]).push(f)},dispatchEvent(e){for(const f of events[e.type]||[])f(e)}};
document.getElementById('mode-select').value='ai';document.getElementById('engine-select').value='alphazero';
global.BoardView=class{setState(s){shown=s}hitTest(){return hit}pulseAt(){}};
const nativeFetch=fetch;global.fetch=(p,o)=>nativeFetch((process.env.TEST_BASE_URL||'http://127.0.0.1:5036')+p,o);
const intervals=[],nativeInterval=setInterval;global.setInterval=(...args)=>{const t=nativeInterval(...args);intervals.push(t);return t};
const root=path.join(__dirname,'../static/js');
for(const name of ['board_data.js','rules_stub.js','api.js','sgf.js','game.js','cnn_panel.js'])
 vm.runInThisContext(fs.readFileSync(path.join(root,name),'utf8'),{filename:name});
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
async function until(p){for(let i=0;i<400;i++){if(p())return;await sleep(25)}throw Error('timeout: '+elements.hint.textContent)}
function clickMove(){const moves=RULES.legalMoves(shown),m=moves.find(m=>m.kind==='eat')||moves[0];
 if(m.from>=0){hit=m.from;elements.board.listeners.click({})}hit=m.to;elements.board.listeners.click({})}
(async()=>{
 await until(()=>shown?.gameId);assert.equal(shown.ply,0);
 await elements['cnn-analyze'].listeners.click();
 assert(elements['cnn-status'].textContent.includes('policy_rl.pt'));
 assert(elements['cnn-status'].textContent.includes('搜索访问比例'));
 assert(!elements['cnn-status'].textContent.includes('初始模型'));
 assert(elements['cnn-value'].textContent.includes('王'));assert.equal(shown.ply,0);
 clickMove();await until(()=>shown.ply===2);assert.equal(shown.turn,1);
 assert(elements['btn-undo'].disabled);elements['btn-undo'].listeners.click({});assert.equal(shown.ply,2);
 let old=shown.gameId;elements['mode-select'].value='ai-king';elements['mode-select'].listeners.change({});
 await until(()=>shown.gameId!==old&&shown.ply===1);assert.equal(shown.turn,2);
 clickMove();await until(()=>shown.ply===3);
 old=shown.gameId;elements['mode-select'].value='human';elements['mode-select'].listeners.change({});
 await until(()=>shown.gameId!==old&&shown.ply===0);clickMove();await until(()=>shown.ply===1);
 await elements['live-resign'].listeners.click({});await until(()=>shown.over);assert.equal(shown.winner,1);
 console.log('PASS: real paired-network analysis; AI both colors; timed no-undo; restart; human move; resign.');
})().catch(e=>{console.error(e);process.exitCode=1}).finally(()=>intervals.forEach(clearInterval));
