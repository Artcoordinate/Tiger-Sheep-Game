const fs=require('fs'),vm=require('vm'),assert=require('assert');global.window=global;const els={};function el(){return {children:[],appendChild(x){this.children.push(x);}}}global.document={getElementById(id){return els[id]??=el()},createElement:el};
const root=require('path').join(__dirname,'../');for(const p of ['static/js/board_data.js','static/js/rules_stub.js'])vm.runInThisContext(fs.readFileSync(root+p,'utf8'));
const html=fs.readFileSync(root+'templates/test.html','utf8');for(const m of html.matchAll(/<script>([\s\S]*?)<\/script>/g))vm.runInThisContext(m[1]);
for(const li of els.out.children)if(li.className==='no')console.log(li.children.map(x=>x.textContent));console.log(els.sum.textContent);assert.equal(els.sum.className,'sum ok');

const st={board:BOARD_LAYOUT.initBoard.slice(),turn:1,phase:1,inHand:15,captured:10,ply:0}; assert.equal(RULES.checkEnd(st),null);st.captured=11;assert.equal(RULES.checkEnd(st).winner,1); console.log("Frontend capture10/11 boundary: PASS");

let g={board:BOARD_LAYOUT.initBoard.slice(),turn:2,phase:2,inHand:0,captured:0,ply:30};
let m=RULES.legalMoves(g)[0],a=m.from,b=m.to;
g=RULES.applyMove(g,m);g.turn=2;
assert(RULES.legalMoves(g).some(m=>m.from===b&&m.to===a));
g=RULES.applyMove(g,{kind:'move',from:b,to:a,over:-1});g.turn=2;
assert(!RULES.legalMoves(g).some(m=>m.from===a&&m.to===b));
assert.equal(RULES.checkEnd({board:BOARD_LAYOUT.initBoard.slice(),turn:1,phase:1,inHand:15,captured:0,ply:999}),null);
console.log('Third per-piece traversal blocked; no 300-ply draw: PASS');
