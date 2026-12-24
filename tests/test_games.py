"""Junior's game moves against a perfect tic-tac-toe player written apart from them, and a few positions with one right answer."""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
﻿import random,time
from jarvis.tools import load_builtin_tools as l, TOOLS; l()
from jarvis.tools import games as G
W=[(0,1,2),(3,4,5),(6,7,8),(0,3,6),(1,4,7),(2,5,8),(0,4,8),(2,4,6)]
won=lambda b,p:any(all(b[i]==p for i in w) for w in W)
def mm(b,p,me):                       # my own perfect player, written apart from theirs
    o="O" if p=="X" else "X"
    if won(b,me): return 1,None
    if won(b,"O" if me=="X" else "X"): return -1,None
    f=[i for i in range(9) if b[i]=="."]
    if not f: return 0,None
    r=[(mm(b[:i]+p+b[i+1:],o,me)[0],i) for i in f]
    return (max if p==me else min)(r)
import re
from types import SimpleNamespace as N
c=N(cfg={},extra={},cancel=None)
def junior(b,p):
    s="\n".join(" ".join(b[i:i+3]) for i in (0,3,6)); r=TOOLS["game_move"].fn(c,game="tic-tac-toe",board=s,turn=p)
    m=re.search(r"r(\d)c(\d)",r) or re.search(r"row (\d).{0,12}col\w* (\d)",r); assert m,r
    return (int(m[1])-1)*3+int(m[2])-1, r
print(junior("O.X.X...O".replace(" ",""),"X")[1][:300])
b="X...X.O.O"   # the lost position: X on 1 and 5, O on 7 and 9 -> must play 8
i,r=junior(b,"X"); print("the lost position: Junior plays cell",i+1,"|",r[:200])
res={"win":0,"draw":0,"LOST":0,"illegal":0}; random.seed(5); t=time.time()
for g in range(30):
    me="XO"[g%2]; b="."*9; p="X"; perfect=g%3!=0
    while True:
        f=[i for i in range(9) if b[i]=="."]
        if won(b,"X") or won(b,"O") or not f: break
        i=junior(b,p)[0] if p==me else (mm(b,p,p)[1] if perfect and len(f)<9 else random.choice(f))
        if b[i]!=".": res["illegal"]+=1; break
        b=b[:i]+p+b[i+1:]; p="O" if p=="X" else "X"
    res["win" if won(b,me) else "LOST" if won(b,"O" if me=="X" else "X") else "draw"]+=1
print(res,round(time.time()-t,1),"s")
assert not res["LOST"] and not res["illegal"]
for k in (dict(game="chess",board="6k1/5ppp/8/8/8/8/5PPP/3R2K1 w - - 0 1"),dict(game="chess",board="r1bqkb1r/pppp1ppp/2n2n2/4p2Q/2B1P3/8/PPPP1PPP/RNB1K1NR w KQkq - 4 4"),
 dict(game="connect four",board="\n".join(["......."]*3+["...X...","...X.O.","...X.O."]),turn="O"),dict(game="wordle",clues="crane ..y.g")): print(k["game"],"->",TOOLS["game_move"].fn(c,**k)[:220].replace("\n"," / "))
