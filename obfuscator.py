#!/usr/bin/env python3
# full_obf.py — Full tier: executor-only, no-XOR state machine + anti-tamper
import re, random, argparse, sys

HEADER = "-- [[ Full tier // executor-only // no-XOR state-machine + anti-tamper ]]\n"
BASE36 = "0123456789abcdefghijklmnopqrstuvwxyz"
POOL_COUNT = 8
ANCHOR_SYMBOLS = list("@#$%&*+-=!?~^<>|/\\:;")

HEARTBEAT_TEMPLATE = """local RunService = game:GetService("RunService")
local ticks = 0
local total = 0
local connection
connection = RunService.Heartbeat:Connect(function(dt)
    ticks = ticks + 1
    total = total + dt
    if ticks >= 5 then connection:Disconnect() end
end)
"""

# ─────────────────────────── helpers ───────────────────────────

def rname(used=None):
    while True:
        c = "_" + random.choice("abcdefghijklmnopqrstuvwxyz") \
            + "".join(random.choice(BASE36) for _ in range(random.randint(2, 4))) \
            + str(random.randint(10, 999))
        if not used or c not in used:
            if used is not None:
                used.add(c)
            return c

def lua_quote(s):
    esc = s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\r", "")
    return '"' + esc + '"'

def lua_byte_str(bs):
    """Siempre 3 dígitos (\\ddd) para evitar ambigüedades en Lua."""
    out = []
    for b in bs:
        out.append("\\" + str(b).zfill(3))
    return '"' + "".join(out) + '"'

def _decode_lua_string_literal(val):
    if len(val) < 2 or val[0] not in ('"', "'") or val[-1] != val[0]:
        return None
    body = val[1:-1]
    out = []
    i, n = 0, len(body)
    esc_map = {"a": "\a", "b": "\b", "f": "\f", "n": "\n", "r": "\r",
               "t": "\t", "v": "\v", "\\": "\\", '"': '"', "'": "'"}
    while i < n:
        ch = body[i]
        if ch != "\\":
            out.append(ch); i += 1; continue
        i += 1
        if i >= n:
            return None
        esc = body[i]
        if esc in esc_map:
            out.append(esc_map[esc]); i += 1
        elif esc.isdigit():
            digits = esc; i += 1
            while i < n and len(digits) < 3 and body[i].isdigit():
                digits += body[i]; i += 1
            v = int(digits)
            if v > 255:
                return None
            out.append(chr(v))
        else:
            out.append(esc); i += 1
    return "".join(out)

def tokenize(code):
    t = []; i, n = 0, len(code)
    while i < n:
        c = code[i]
        if c == "-" and i + 1 < n and code[i + 1] == "-":
            if i + 3 < n and code[i + 2] == "[":
                m = re.match(r'--\[(=*)\[', code[i:])
                if m:
                    eq = m.group(1); close = "]" + eq + "]"
                    j = code.find(close, i + len(m.group(0)))
                    if j != -1:
                        t.append(("cmt", code[i:j + len(close)])); i = j + len(close); continue
            j = code.find("\n", i)
            if j == -1:
                t.append(("cmt", code[i:])); i = n
            else:
                t.append(("cmt", code[i:j])); i = j
        elif c in ('"', "'"):
            q = c; j = i + 1
            while j < n:
                if code[j] == "\\":
                    j += 2; continue
                if code[j] == q:
                    break
                j += 1
            t.append(("str", code[i:min(j + 1, n)])); i = min(j + 1, n)
        elif c == "[":
            m = re.match(r'\[(=*)\[', code[i:])
            if m:
                eq = m.group(1); close = "]" + eq + "]"
                j = code.find(close, i + len(m.group(0)))
                if j != -1:
                    t.append(("str", code[i:j + len(close)])); i = j + len(close); continue
            t.append(("sym", c)); i += 1
        elif c.isspace():
            t.append(("ws", c)); i += 1
        elif c.isdigit():
            j = i; dot = False
            while j < n and (code[j].isdigit() or (code[j] == "." and not dot and j + 1 < n and code[j + 1].isdigit())):
                if code[j] == ".":
                    dot = True
                j += 1
            t.append(("num", code[i:j])); i = j
        elif c.isalnum() or c == "_":
            j = i
            while j < n and (code[j].isalnum() or code[j] == "_"):
                j += 1
            t.append(("ident", code[i:j])); i = j
        else:
            t.append(("sym", c)); i += 1
    return t

def minify(code):
    m = [(k, v) for k, v in tokenize(code) if k not in ("ws", "cmt")]
    blk = {"local", "function", "return", "then", "do", "else", "elseif", "end", "until", "in"}
    out = []
    for idx, (kind, tok) in enumerate(m):
        out.append(tok)
        if idx < len(m) - 1:
            nxt = m[idx + 1][1]
            lw = tok[-1].isalnum() or tok[-1] == "_"
            rw = nxt[0].isalnum() or nxt[0] == "_"
            if (lw and rw) or (tok in blk and nxt not in (";", ",", ")", "]", "}")):
                out.append(" ")
    return "".join(out).strip()

def obf_number(n):
    """Ofusca números SIN XOR: solo +, -, *."""
    m = random.randint(0, 2)
    if m == 0:
        a = random.randint(10, 999)
        return f"({a}-{a - n})"
    if m == 1:
        k = random.randint(2, 9); r = n % k; q = (n - r) // k
        return f"({q}*{k}+{r})" if r else f"({q}*{k})"
    d = random.randint(1, 250)
    return f"({n + d}-{d})"

def opaque_pred():
    """Predicado opaco SIN XOR: (r*0==0) siempre es verdadero."""
    r = random.randint(1, 99)
    return f"({r}*0==0)"

def frag_str_no_xor(s):
    """Fragmenta un string byte a byte usando solo +, -, * (sin XOR)."""
    raw = s.encode("utf-8")
    if not raw:
        return "''"
    chunks = []
    for b in raw:
        mode = random.randint(0, 2)
        if mode == 0:
            d = random.randint(1, 35)
            chunks.append(f"({b + d}-{d})")
        elif mode == 1:
            k = random.randint(2, 4); r = b % k; q = b // k
            chunks.append(f"({q}*{k}+{r})" if r else f"({q}*{k})")
        else:
            d1 = random.randint(1, 15); d2 = random.randint(1, 15)
            chunks.append(f"({b + d1 + d2}-{d1}-{d2})")
    return f"string.char({','.join(chunks)})"

def generate_pool_tag():
    return "[pool.a.d.d." + "".join(random.choice(ANCHOR_SYMBOLS) for _ in range(6)) + "]"

# ─────────────────────────── renombrado y strings ───────────────────────────

def obfuscate_identifiers(code, protected):
    kws = {"and", "break", "do", "else", "elseif", "end", "false", "for", "function",
           "if", "in", "local", "nil", "not", "or", "repeat", "return", "then", "true",
           "until", "while", "pcall", "type", "math", "string", "table", "bit32",
           "game", "task", "loadstring", "load", "getfenv", "getgenv", "setfenv",
           "debug", "ipairs", "pairs", "next", "tostring", "rawget", "rawset",
           "setmetatable", "getmetatable", "typeof", "coroutine", "buffer", "os",
           "Instance", "workspace", "clonefunction", "hookfunction", "collectgarbage",
           "gethui", "UDim2", "Color3", "_G", "Enum"}
    kws.update(protected)

    tokens = tokenize(code)
    locals_ = set()
    used = set(kws)

    for idx, (kind, val) in enumerate(tokens):
        if kind == "ident" and val == "local":
            j = idx + 1
            while j < len(tokens) and tokens[j][0] == "ws":
                j += 1
            if j < len(tokens) and tokens[j][0] == "ident" and tokens[j][1] == "function":
                j += 1
                while j < len(tokens) and tokens[j][0] == "ws":
                    j += 1
                if j < len(tokens) and tokens[j][0] == "ident":
                    v = tokens[j][1]
                    if v not in kws and len(v) > 1:
                        locals_.add(v)
            else:
                while j < len(tokens):
                    if tokens[j][0] == "ident":
                        v = tokens[j][1]
                        if v not in kws and len(v) > 1:
                            locals_.add(v)
                        j += 1
                        while j < len(tokens) and tokens[j][0] == "ws":
                            j += 1
                        if j < len(tokens) and tokens[j][0] == "sym" and tokens[j][1] == ",":
                            j += 1
                            while j < len(tokens) and tokens[j][0] == "ws":
                                j += 1
                            continue
                    break

    mapping = {v: rname(used) for v in sorted(locals_)}
    if not mapping:
        return code

    out = []
    for idx, (kind, val) in enumerate(tokens):
        if kind == "ident" and val in mapping:
            prev = ""
            for p in range(idx - 1, -1, -1):
                if tokens[p][0] not in ("ws", "cmt"):
                    prev = tokens[p][1]; break
            if prev not in (".", ":"):
                out.append(mapping[val]); continue
        out.append(val)
    return "".join(out)

def obfuscate_strings_and_numbers(code, encrypt_strings=True, obfuscate_nums=True):
    tokens = tokenize(code)
    out = []
    for idx, (kind, val) in enumerate(tokens):
        if kind == "str" and encrypt_strings:
            nxt = ""
            for ni in range(idx + 1, len(tokens)):
                if tokens[ni][0] not in ("ws", "cmt"):
                    nxt = tokens[ni][1]; break
            prv = ""
            for pi in range(idx - 1, -1, -1):
                if tokens[pi][0] not in ("ws", "cmt"):
                    prv = tokens[pi][1]; break
            if prv == "[" and nxt == "]":
                out.append(val); continue
            dec = _decode_lua_string_literal(val)
            if dec is not None and 0 < len(dec) <= 200:
                out.append(frag_str_no_xor(dec)); continue
            out.append(val)
        elif kind == "num" and obfuscate_nums:
            prv = ""
            for pi in range(idx - 1, -1, -1):
                if tokens[pi][0] not in ("ws", "cmt"):
                    prv = tokens[pi][1]; break
            if "." not in val and val.isdigit() and prv not in (".", ":"):
                n = int(val)
                if 0 <= n <= 5000:
                    out.append(obf_number(n)); continue
            out.append(val)
        else:
            out.append(val)
    return "".join(out)

# ─────────────────────────── macros ───────────────────────────

def apply_moonveil_style_macros(code):
    code = re.sub(r"\b(?:MS|MV)_OMIT\s*\([^)]*\)\s*;?", "", code)
    code = re.sub(r"\b(?:MS|MV)_OMIT\b[^\n]*", "", code)
    code = re.sub(r"\b(?:MS|MV)_CRASH\s*\(\s*\)", "return", code)

    def _line(m):
        return obf_number(code[:m.start()].count("\n") + 1)
    code = re.sub(r"\b(?:MS|MV)_LINE\s*\(\s*\)", _line, code)

    code = re.sub(r"\b(?:MS|MV)_OPAQUE\s*\(\s*([^)]*)\s*\)",
                  lambda m: f"({opaque_pred()} and ({m.group(1).strip() or 'true'}))", code)
    code = re.sub(r"\b(?:MS|MV)_ASSUME\s*\(\s*([^)]+)\s*\)",
                  lambda m: f"if not ({m.group(1).strip()}) then return end", code)
    code = re.sub(r"\b(?:MS|MV)_PRECHECK\s*\(\s*\)",
                  "if type(game)~='userdata' and type(game)~='table' then return end", code)
    code = re.sub(r"\b(?:MS|MV)_REWRITE\s*\(\s*([^)]+)\s*\)",
                  lambda m: f"(function()return ({m.group(1).strip()})end)()", code)
    code = re.sub(r"\b(?:MS|MV)_ENC_FUNC\s*\(\s*(function\b.*?\bend)\s*\)",
                  lambda m: f"(function(...)return ({m.group(1).strip()})(...)end)", code)

    def _frag(m):
        dec = _decode_lua_string_literal(m.group(1).strip())
        return frag_str_no_xor(dec) if dec is not None else "''"
    code = re.sub(r"\b(?:MS|MV)_(?:VAULT|ENC_STR|FRAG_STR)\s*\(\s*([^)]+)\s*\)", _frag, code)

    code = re.sub(r"\b(?:MS|MV)_SHIELD\s*\(\s*([^)]+)\s*\)",
                  lambda m: f"(function()local _p={opaque_pred()} if _p then return ({m.group(1).strip()}) end return ({m.group(1).strip()}) end)()", code)
    code = re.sub(r"\b(?:MS|MV)_(?:SELF_DESTRUCT|CHECK)\s*\(\s*([^)]+)\s*\)",
                  lambda m: f"if not ({m.group(1).strip()}) then return end", code)
    code = re.sub(r"\b(?:MS|MV)_SPLIT\s*\(\s*([^)]+)\s*\)",
                  lambda m: f"((function()return ({m.group(1).strip()})end)())", code)
    code = re.sub(r"\b(?:MS|MV)_JUNK\s*\(\s*(\d+)\s*\)",
                  lambda m: " ".join(f"local _{rname()}={random.randint(1,9999)}" for _ in range(int(m.group(1)))), code)
    code = re.sub(r"\b(?:MS|MV)_FAKE_BRANCH\b",
                  lambda m: f"if {opaque_pred()} then local _x={random.randint(1,99)} _x=_x end", code)
    code = re.sub(r"\b(?:MS|MV)_NO_INLINE\s*\(\s*(function\b.*?\bend)\s*\)",
                  lambda m: f"(function(...)local _f={m.group(1).strip()} return _f(...) end)", code)
    code = re.sub(r"\b(?:MS|MV)_WATERMARK\b", lua_quote(rname()), code)
    code = re.sub(r"\b(?:MS|MV)_INDEX_TO_NUM\s*\(\s*([^,\s]+)\s*,\s*([^)]+)\s*\)",
                  lambda m: f"{m.group(1).strip()}[{obf_number(int(m.group(2).strip())) if m.group(2).strip().isdigit() else m.group(2).strip()}]", code)
    code = re.sub(r"\b(?:MS|MV)_(?:INLINE|VM|CFF|COMPRESS|OBFUSCATED)\s*\(\s*([^)]*)\s*\)",
                  lambda m: m.group(1).strip() if m.group(1).strip() else "", code)
    code = re.sub(r"\bATTRIBUTE\s*\([^)]*\)", "", code)
    return code

# ─────────────────────────── bootstrap ───────────────────────────

def build_bootstrap_helpers(v_t, v_ch, v_by, v_rp, v_tc, v_ti, v_fl, v_rn, v_rt, v_dt):
    return (
        f"local {v_t}=type "
        f"local {v_fl}=({v_t}(math)=='table'and {v_t}(math.floor)=='function')and math.floor or function(x)return x-(x%1)end "
        f"local {v_rn}=({v_t}(math)=='table'and {v_t}(math.random)=='function')and math.random or function(a)return a or 0 end "
        f"local {v_ch}=({v_t}(string)=='table'and {v_t}(string.char)=='function')and string.char or function()return''end "
        f"local {v_by}=({v_t}(string)=='table'and {v_t}(string.byte)=='function')and string.byte or function()return 0 end "
        f"local {v_rp}=({v_t}(string)=='table'and {v_t}(string.rep)=='function')and string.rep or function(s,n)local o=''for _=1,n do o=o..tostring(s or '')end return o end "
        f"local {v_tc}=({v_t}(table)=='table'and {v_t}(table.concat)=='function')and table.concat or function(t)local o=''if {v_t}(t)=='table'then for _,v in ipairs(t)do o=o..tostring(v or '')end end return o end "
        f"local {v_ti}=({v_t}(table)=='table'and {v_t}(table.insert)=='function')and table.insert or function(t,v)if {v_t}(t)=='table' then t[#t+1]=v end end "
        f"local {v_rt}=nil "
        f"if {v_t}(getgenv)=='function' then local _ok,_gv=pcall(getgenv) if _ok and {v_t}(_gv)=='table' then {v_rt}=_gv end end "
        f"if {v_t}({v_rt})~='table' then {v_rt}=_G end "
        f"local {v_dt}={{}} "
    )

# ─────────────────────────── capa 1: Executor Gate ───────────────────────────

def build_executor_gate():
    f_score = rname()
    f_total = rname()
    pk = "_" + rname()
    pv = random.randint(10000, 99999)
    checks = [
        "(function() local f=(type(identifyexecutor)=='function' and identifyexecutor) or (type(getexecutorname)=='function' and getexecutorname) if not f then return false end local ok,n=pcall(f) return ok and type(n)=='string' and #n>0 and #n<100 end)()",
        "(function() return type(game)=='userdata' end)()",
        "(function() return type(game)=='userdata' and game.PlaceId>0 end)()",
        "(function() return type(typeof)=='function' and typeof(game)=='Instance' end)()",
        "(function() local ok,p=pcall(function() return game:GetService('Players') end) if not ok or not p then return false end local ok2,lp=pcall(function() return p.LocalPlayer end) return ok2 and lp~=nil end)()",
        "(function() local ok,rs=pcall(function() return game:GetService('RunService') end) if not ok or not rs then return false end local ok2,c=pcall(function() return rs:IsClient() end) return ok2 and c==true end)()",
        "(function() return type(task)=='table' and type(task.spawn)=='function' and type(task.wait)=='function' and type(task.delay)=='function' end)()",
        "(function() if type(debug)~='table' or type(debug.getinfo)~='function' then return false end local ok,i=pcall(debug.getinfo,1,'S') return ok and type(i)=='table' and type(i.source)=='string' and #i.source>0 end)()",
        "(function() if type(coroutine)~='table' or type(coroutine.running)~='function' then return false end local ok,co=pcall(coroutine.running) return ok and type(co)=='thread' end)()",
        "(function() return type(getgc)=='function' or type(getreg)=='function' or type(gethui)=='function' or type(getsenv)=='function' or type(getscriptclosure)=='function' end)()",
        "(function() if type(string)~='table' or type(string.dump)~='function' then return false end local ok,d=pcall(string.dump,function() return 42 end) return ok and type(d)=='string' and #d>=10 end)()",
        f"(function() if type(getgenv)~='function' then return false end local ok,e=pcall(getgenv) if not ok or type(e)~='table' then return false end e[{lua_quote(pk)}]={pv} local ok2,e2=pcall(getgenv) if not ok2 or type(e2)~='table' then e[{lua_quote(pk)}]=nil return false end local r=e2[{lua_quote(pk)}]=={pv} e[{lua_quote(pk)}]=nil return r end)()",
    ]
    random.shuffle(checks)
    body = f"local {f_score},{f_total}=0,0 local _c=function(f) {f_total}={f_total}+1 local ok,r=pcall(f) if ok and r then {f_score}={f_score}+1 end end "
    for c in checks:
        body += f"_c({c}) "
    body += f"if {f_score}<9 then return end "
    return body

# ─────────────────────────── capa 2: Anti-Env-Logger ───────────────────────────

def build_anti_env_logger():
    f_ok = rname()
    return f"""
do
local {f_ok}=true
local function _clean(fn)
    if type(fn)~="function" then return false end
    local ok,s=pcall(tostring,fn)
    if not ok or type(s)~="string" then return false end
    return s:match("^function: 0x")~=nil or s:match("^function: builtin")~=nil or s:match("^function: <")~=nil
end
if type(print)=="function" and not _clean(print) then {f_ok}=false end
if type(warn)=="function" and not _clean(warn) then {f_ok}=false end
if type(pcall)=="function" and not _clean(pcall) then {f_ok}=false end
if type(getgenv)=="function" and type(getmetatable)=="function" then
    local ok,e=pcall(getgenv)
    if ok and type(e)=="table" then
        local ok2,mt=pcall(getmetatable,e)
        if ok2 and type(mt)=="table" and (mt.__index~=nil or mt.__newindex~=nil) then {f_ok}=false end
    end
end
if type(debug)=="table" and type(debug.gethook)=="function" then
    local ok,hk=pcall(debug.gethook)
    if ok and hk~=nil then {f_ok}=false end
end
if type(debug)=="table" and type(debug.getupvalue)=="function" and type(loadstring)=="function" then
    local ok,n=pcall(debug.getupvalue,loadstring,1)
    if ok and type(n)=="string" and #n>0 then {f_ok}=false end
end
if type(debug)=="table" and type(debug.getregistry)=="function" then
    local ok,reg=pcall(debug.getregistry)
    if ok and type(reg)=="table" and reg.__state_xyz~=nil then {f_ok}=false end
end
if not {f_ok} then return end
end
"""

# ─────────────────────────── capa 3: Anti-Tamper Core ───────────────────────────

def build_anti_tamper_core(pool_list_lua):
    f_flag = rname(); f_pools = rname(); f_root = rname()
    f_safe = rname(); f_corrupt = rname(); f_has = rname()
    ck_pools = rname(); ck_globals = rname(); ck_hooks = rname()
    ck_meta = rname(); ck_env = rname(); ck_timing = rname()
    ck_upv = rname(); ck_gc = rname(); ck_dump = rname()
    ck_proxy = rname(); ck_line = rname()

    s_hook = frag_str_no_xor("^function: 0x0000")
    s_info = frag_str_no_xor("u")
    s_cat = frag_str_no_xor("cat")
    s_dog = frag_str_no_xor("dog")
    s_math = frag_str_no_xor("math")
    s_envk = frag_str_no_xor("env")
    s_envo = frag_str_no_xor("env_ok")
    s_val = frag_str_no_xor("val")
    s_junk = frag_str_no_xor("x9z_corrupt")

    return f"""
local {f_flag}=false
local {f_pools}={pool_list_lua}
local {f_root}=nil
if type(getgenv)=='function' then
    local _ok,_gv=pcall(getgenv)
    if _ok and type(_gv)=='table' then {f_root}=_gv end
end
if type({f_root})~='table' then {f_root}=_G end
local function {f_safe}(fn,...) if type(fn)~='function' then return false,nil end if type(pcall)=='function' then return pcall(fn,...) end return true,fn(...) end
local function {f_corrupt}()
    {f_flag}=true
    if type({f_pools})=='table' then
        for k in pairs({f_pools}) do {f_pools}[k]={s_junk} end
        for _,key in ipairs({f_pools}) do
            if type(key)=='string' then
                if type({f_root})=='table' then {f_root}[key]=nil end
                if type(_G)=='table' then _G[key]=nil end
            end
        end
    end
end
local function {f_has}(key)
    if type({f_root})=='table' and {f_root}[key]==true then return true end
    if type(_G)=='table' and _G[key]==true then return true end
    return false
end
local function {ck_pools}()
    if {f_flag} then return end
    if type({f_pools})~='table' or #{f_pools}<8 then {f_corrupt}() return end
    for _,k in ipairs({f_pools}) do if not {f_has}(k) then {f_corrupt}() return end end
end
local function {ck_globals}()
    if {f_flag} then return end
    if type(type)~='function' or type(pcall)~='function' or type(tostring)~='function' then {f_corrupt}() return end
    if type(string)~='table' or type(string.char)~='function' or type(string.len)~='function' then {f_corrupt}() return end
    if type(table)~='table' or type(table.concat)~='function' then {f_corrupt}() return end
    if type(math)~='table' or type(math.floor)~='function' then {f_corrupt}() return end
    if math.floor(1.5)~=1 or string.len({s_cat})~=3 then {f_corrupt}() end
end
local function {ck_hooks}()
    if {f_flag} then return end
    for _,fn in ipairs({{print,warn,error,loadstring,load}}) do
        if type(fn)=='function' and type(tostring)=='function' then
            local o,s={f_safe}(tostring,fn)
            if o and type(s)=='string' and s:match({s_hook}) then {f_corrupt}() return end
        end
    end
    if type(debug)=='table' and type(debug.gethook)=='function' then
        local ok,hk={f_safe}(debug.gethook)
        if ok and hk~=nil then {f_corrupt}() return end
    end
    if type(debug)=='table' and type(debug.getinfo)=='function' then
        local ok,i={f_safe}(debug.getinfo,function()end,{s_info})
        if not ok or type(i)~='table' or i.nups==nil then {f_corrupt}() end
    end
end
local function {ck_meta}()
    if {f_flag} then return end
    if type(coroutine)=='table' and type(coroutine.create)=='function' and type(coroutine.resume)=='function' then
        local co=coroutine.create(function() coroutine.yield(10); coroutine.yield(20) end)
        local _,v1=coroutine.resume(co); local _,v2=coroutine.resume(co)
        if v1~=10 or v2~=20 then {f_corrupt}() return end
    end
    if type(setmetatable)=='function' and type(getmetatable)=='function' then
        local mt=setmetatable({{}},{{__index=function(_,k) return tostring(k)..'_ok' end}})
        if mt[{s_envk}]~={s_envo} then {f_corrupt}() return end
        local lk=setmetatable({{}},{{__metatable={s_envo}}})
        if getmetatable(lk)~={s_envo} then {f_corrupt}() return end
        local rt=setmetatable({{}},{{__newindex=function()end}})
        if type(rawset)=='function' and type(rawget)=='function' then
            rawset(rt,{s_val},42)
            if rawget(rt,{s_val})~=42 then {f_corrupt}() end
        end
    end
end
local function {ck_env}()
    if {f_flag} then return end
    if type(string)=='table' and type(string.char)=='function' then
        local o,r={f_safe}(string.char,nil)
        if o and r=='' then {f_corrupt}() return end
    end
    if type(debug)=='table' and type(debug.getconstants)=='function' and type(debug.setconstant)=='function' then
        local function probe() local a={s_cat} return a end
        local okC,c={f_safe}(debug.getconstants,probe)
        local idx=nil
        if okC and type(c)=='table' then
            for i,v in pairs(c) do if v=={s_cat} then idx=i break end end
        end
        if idx and idx>0 then
            local st={f_safe}(debug.setconstant,probe,idx,{s_dog})
            if st and probe()=={s_dog} then {f_corrupt}() return end
        end
    end
end
local function {ck_upv}()
    if {f_flag} then return end
    if type(debug)=='table' and type(debug.getupvalue)=='function' then
        local function p() local z=7 return function() return z end end
        local f=p()
        local ok,n,v={f_safe}(debug.getupvalue,f,1)
        if ok and (n==nil or v~=7) then {f_corrupt}() end
    end
end
local function {ck_gc}()
    if {f_flag} then return end
    if type(collectgarbage)=='function' then
        local ok,b={f_safe}(collectgarbage,'count')
        if ok and type(b)=='number' then
            local x={{}} for i=1,1000 do x[i]=i end
            {f_safe}(collectgarbage,'collect')
            local ok2,a={f_safe}(collectgarbage,'count')
            if ok2 and type(a)=='number' and a<b then {f_corrupt}() end
        end
    end
end
local function {ck_dump}()
    if {f_flag} then return end
    if type(string)=='table' and type(string.dump)=='function' then
        local f=function() return 't' end
        local ok,d={f_safe}(string.dump,f)
        if not ok or type(d)~='string' or #d<10 then {f_corrupt}() end
    end
end
local function {ck_proxy}()
    if {f_flag} then return end
    if type(newproxy)=='function' then
        local ok,p={f_safe}(newproxy,false)
        if not ok or type(p)~='userdata' then {f_corrupt}() end
    end
end
local function {ck_line}()
    if {f_flag} then return end
    if type(debug)=='table' and type(debug.sethook)=='function' and type(debug.gethook)=='function' then
        local f=function() return 1 end
        local ok1={f_safe}(debug.sethook,f,'',0)
        if ok1 then
            local ok2,hk={f_safe}(debug.gethook)
            if ok2 and hk~=nil then {f_corrupt}() end
            {f_safe}(debug.sethook)
        end
    end
end
local function {ck_timing}()
    if {f_flag} then return end
    if type(os)=='table' and type(task)=='table' and type(math)=='table' then
        local c,w,m=os.clock,task.wait,math.sin
        if type(c)=='function' and type(w)=='function' and type(m)=='function' then
            local t1=c(); w(0.15); local t2=c()
            if (t2-t1)>=0.14 and (t2-t1)<0.8 then
                local a=0; local t3=c()
                for i=1,100000 do a=a+m(i*0.05) end
                local t4=c()
                if (t4-t3)<=0.0001 or (type({f_root})=='table' and {f_root}[{s_math}]~=nil and type({f_root}[{s_math}])~='table') then
                    {f_corrupt}()
                end
            end
        end
    end
end
{ck_pools}() {ck_globals}() {ck_hooks}() {ck_meta}() {ck_env}() {ck_upv}() {ck_gc}() {ck_dump}() {ck_proxy}() {ck_line}() {ck_timing}()
if {f_flag} then return end
"""

# ─────────────────────────── capa 4: Payload State Machine NO-XOR ───────────────────────────

def build_payload_layer(payload, v_ch, v_by):
    raw = payload.encode("utf-8")
    if not raw:
        raw = b"-- empty\n"

    # Decidir número de decoys según tamaño
    if len(raw) > 50000:
        num_decoys = 2
    elif len(raw) > 20000:
        num_decoys = 3
    else:
        num_decoys = random.randint(4, 6)

    total = num_decoys + 1
    real_pos = random.randint(1, total)              # 1-indexed
    wrong_pos = (real_pos % total) + 1               # siempre diferente
    shift_real = random.randint(1, 254)

    encoded = []
    shifts = []
    for i in range(1, total + 1):
        if i == real_pos:
            encoded.append(bytes((b + shift_real) % 256 for b in raw))
            shifts.append(shift_real)
        else:
            decoy_raw = bytes(random.randint(0, 255) for _ in range(len(raw)))
            decoy_shift = random.randint(1, 254)
            encoded.append(bytes((b + decoy_shift) % 256 for b in decoy_raw))
            shifts.append(decoy_shift)

    lists_lua = "{" + ",".join(lua_byte_str(e) for e in encoded) + "}"
    shifts_lua = "{" + ",".join(str(s) for s in shifts) + "}"

    # Computar real_pos con matemática opaca: ((n1*n2+n3)%total)+1
    n1 = random.randint(100, 9999)
    n2 = random.randint(100, 9999)
    n3 = ((real_pos - 1 - n1 * n2) % total) + random.randint(1, 20) * total
    idx_expr = f"(({n1}*{n2}+{n3})%{total})+1"

    # Variables Lua
    v_lists = rname(); v_shifts = rname(); v_idx = rname()
    v_ok = rname(); v_out = rname(); v_enc = rname()
    v_sh = rname(); v_i = rname(); v_b = rname()
    v_ld = rname(); v_fn = rname(); v_o = rname()

    # Checks por transición
    checks = [
        "(function() return type(game)=='userdata' end)()",
        "(function() return type(typeof)=='function' and typeof(game)=='Instance' end)()",
        "(function() local ok,p=pcall(function() return game:GetService('Players') end) if not ok or not p then return false end local ok2,lp=pcall(function() return p.LocalPlayer end) return ok2 and lp~=nil end)()",
        "(function() local ok,rs=pcall(function() return game:GetService('RunService') end) if not ok or not rs then return false end local ok2,c=pcall(function() return rs:IsClient() end) return ok2 and c==true end)()",
        "(function() return type(task)=='table' and type(task.spawn)=='function' end)()",
        "(function() if type(debug)~='table' or type(debug.getinfo)~='function' then return false end local ok,i=pcall(debug.getinfo,1,'S') return ok and type(i)=='table' and type(i.source)=='string' end)()",
        "(function() return type(string)=='table' and type(string.dump)=='function' end)()",
        "(function() local ok,c=pcall(function() return type(coroutine)=='table' and coroutine.running() end) return ok and c~=nil end)()",
    ]
    random.shuffle(checks)

    code = (
        f"local {v_lists}={lists_lua} "
        f"local {v_shifts}={shifts_lua} "
        f"local {v_idx}={idx_expr} "
        f"local {v_ok}=true "
    )
    for chk in checks:
        code += f"if not {chk} then {v_ok}=false {v_idx}={wrong_pos} end "

    code += (
        f"local {v_out}='' "
        f"local {v_enc}={v_lists}[{v_idx}] "
        f"local {v_sh}={v_shifts}[{v_idx}] "
        f"if type({v_enc})=='string' and type({v_sh})=='number' then "
        f"for {v_i}=1,#{v_enc} do "
        f"{v_b}=(({v_by}({v_enc},{v_i})-{v_sh})%256) "
        f"{v_out}={v_out}..{v_ch}({v_b}) "
        f"end end "
        f"{v_lists}=nil {v_shifts}=nil {v_enc}=nil {v_sh}=nil "
    )

    code += (
        f"if {v_ok} and #{v_out}>0 then "
        f"local {v_ld}=(type(loadstring)=='function' and loadstring) or (type(load)=='function' and load) or nil "
        f"if {v_ld} then "
        f"local {v_o},{v_fn}=pcall({v_ld},{v_out}) "
        f"if {v_o} and type({v_fn})=='function' then "
        f"{v_out}=nil {v_ld}=nil "
        f"pcall({v_fn}) "
        f"end end end "
    )
    return code

# ─────────────────────────── filler + CFG ───────────────────────────

def build22kBlock(pool_tags, v_t, v_rt):
    tbl = rname()
    soup = [f"local {tbl}={{}}"]
    while len("".join(soup)) < 2880:
        tag = lua_quote(random.choice(pool_tags))
        v = rname(); k = random.randint(1, 9999)
        sval = "".join(random.choice(BASE36) for _ in range(random.randint(14, 34)))
        pred = opaque_pred()
        guard = f"if {v_t}({v_rt})=='table' and {v_rt}[{tag}]~=true then return end "
        soup.append(f"if {pred} then {guard}local {v}='{sval}' {tbl}[{k}]={v} end ")
    soup.append(f"{tbl}=nil ")
    return "".join(soup)

def flatten_control_flow(statements, v_t):
    if not statements:
        return ""
    s = rname(); d = rname(); f = rname()
    states = [random.randint(1000, 99999) for _ in range(len(statements) + 1)]
    idxs = list(range(len(statements)))
    random.shuffle(idxs)
    end = states[-1]
    m = {}
    for pos, si in enumerate(idxs):
        m[states[pos]] = (statements[si], states[pos + 1] if pos + 1 < len(idxs) else end)
    entries = [f"[{sid}]=function() {stmt} {s}={nxt} end" for sid, (stmt, nxt) in m.items()]
    return (
        f"local {s}={states[0]} "
        f"local {d}={{{','.join(entries)}}} "
        f"while {s}~={end} do "
        f"local {f}={d}[{s}] "
        f"if {v_t}({f})=='function' then {f}() else {s}={end} end "
        f"end {d}=nil "
    )

def get_extra_protections(pool_tags):
    s_mt = frag_str_no_xor("locked")
    s_chk = frag_str_no_xor("a")
    checks = "\n".join(
        f'if type(getgenv)=="function" then local _okG,_gvG=pcall(getgenv) if _okG and type(_gvG)=="table" and _gvG[{lua_quote(t)}]~=true and (type(_G)~="table" or _G[{lua_quote(t)}]~=true) then return end end'
        for t in pool_tags
    )
    return f"""
if type(pcall)=="function" then
    pcall(function()
{checks}
        if math.floor(1.5)~=1 then return end
        if string.len({s_chk})~=1 then return end
        local t=setmetatable({{}},{{__metatable={s_mt}}})
        if getmetatable(t)~={s_mt} then return end
    end)
end
"""

# ─────────────────────────── anti-dump + watermark ───────────────────────────

def build_anti_dump():
    f_ok = rname(); f_d = rname()
    return f"""
do
local {f_ok}=true
if type(string)=="table" and type(string.dump)=="function" then
    local {f_d}=function() return 1 end
    local ok,r=pcall(string.dump,{f_d})
    if not ok or type(r)~="string" or #r<10 then {f_ok}=false end
end
if type(debug)=="table" and type(debug.getupvalue)=="function" then
    local function p() local z=7 return function() return z end end
    local fn=p()
    local ok2,n2,v2=pcall(debug.getupvalue,fn,1)
    if not ok2 or n2~="" and v2~=7 then
        if type(v2)~="number" or v2~=7 then {f_ok}=false end
    end
end
if not {f_ok} then return end
end
"""

def build_watermark():
    tag = rname(); val = rname()
    return f'local {tag}="{rname()}{random.randint(100000, 999999)}" local {val}={tag}:len()+{tag}:byte(1) '

# ─────────────────────────── wrapper + validación ───────────────────────────

def wrap_final_code(code, pool_tags):
    v_fn = rname(); v_runner = rname(); v_guard = rname()
    v_init = rname(); v_chk = rname(); v_root = rname()
    v_gv = rname()
    g_key = frag_str_no_xor("_G")
    gv_key = frag_str_no_xor("getgenv")
    hk_pat = frag_str_no_xor("^function: 0x0000")

    pool_init = " ".join(
        f"if type({v_root})=='table' then {v_root}[{lua_quote(t)}]=true end if type(_G)=='table' then _G[{lua_quote(t)}]=true end "
        for t in pool_tags
    )
    pool_checks = " ".join(
        f"if (type({v_root})~='table' or {v_root}[{lua_quote(t)}]~=true) and (type(_G)~='table' or _G[{lua_quote(t)}]~=true) then return false end "
        for t in pool_tags
    )

    resolve = (
        f"local {v_root}=nil "
        f"local {v_gv}=(type(getgenv)=='function' and getgenv) or (type(_G)=='table' and type(_G[{gv_key}])=='function' and _G[{gv_key}]) or nil "
        f"if type({v_gv})=='function' then "
        f"local _okV,_gvV=pcall({v_gv}) "
        f"if _okV and type(_gvV)=='table' then {v_root}=_gvV end "
        f"end "
        f"if type({v_root})~='table' then {v_root}=(type(_G)=='table' and type(_G[{g_key}])=='table' and _G[{g_key}]) or _G end "
    )

    wrapper = (
        f"local {v_guard}=false "
        f"local function {v_init}() {resolve} {pool_init} end "
        f"local function {v_chk}() "
        f"{resolve} "
        f"{pool_checks} "
        f"if type(debug)=='table' and type(debug.gethook)=='function' then "
        f"local _ok,_hk=pcall(debug.gethook) "
        f"if _ok and _hk~=nil then return false end "
        f"end "
        f"if type(print)=='function' and type(tostring)=='function' then "
        f"local _okS,_ps=pcall(tostring,print) "
        f"if _okS and type(_ps)=='string' and _ps:match({hk_pat}) then return false end "
        f"end "
        f"return true "
        f"end "
        f"local function {v_fn}() "
        f"if {v_guard} then return end "
        f"{v_guard}=true "
        f"{v_init}() "
        f"if not {v_chk}() then return end "
        f"{code} "
        f"end "
        f"local {v_runner}=function() if type({v_fn})=='function' then return {v_fn}() end end "
        f"if type({v_runner})=='function' then {v_runner}() end"
    )
    return minify(wrapper)

def validate_generated_lua(code):
    tokens = tokenize(code)
    dp = db = dc = 0
    for kind, val in tokens:
        if kind == "sym":
            if val == "(": dp += 1
            elif val == ")": dp -= 1
            elif val == "[": db += 1
            elif val == "]": db -= 1
            elif val == "{": dc += 1
            elif val == "}": dc -= 1
    if dp or db or dc:
        raise ValueError(f"Unbalanced delimiters: ()={dp}, []={db}, {{}}={dc}")

# ─────────────────────────── orchestrator ───────────────────────────

def obfuscate(src, seed=0, repeat_22k=2):
    if not src:
        src = 'print("empty source")'
    random.seed(seed)

    v_t = rname(); v_ch = rname(); v_by = rname()
    v_rp = rname(); v_tc = rname(); v_ti = rname()
    v_fl = rname(); v_rn = rname(); v_rt = rname(); v_dt = rname()

    pool_tags = [generate_pool_tag() for _ in range(POOL_COUNT)]
    pool_list_lua = "{" + ",".join(lua_quote(t) for t in pool_tags) + "}"

    # Procesar código del usuario
    src = apply_moonveil_style_macros(src)
    src = minify(src)
    protected = {v_t, v_ch, v_by, v_rp, v_tc, v_ti, v_fl, v_rn, v_rt, v_dt}
    src = obfuscate_identifiers(src, protected)
    src = obfuscate_strings_and_numbers(src, encrypt_strings=True, obfuscate_nums=True)

    # Construir capas
    bootstrap = build_bootstrap_helpers(v_t, v_ch, v_by, v_rp, v_tc, v_ti, v_fl, v_rn, v_rt, v_dt)
    executor_gate = minify(build_executor_gate())
    env_logger = minify(build_anti_env_logger())
    anti_dump = minify(build_anti_dump())
    watermark = minify(build_watermark())
    anti_tamper = minify(build_anti_tamper_core(pool_list_lua))
    extra = minify(get_extra_protections(pool_tags))

    # Registrar pools con CFG plana
    reg_statements = [
        f"if {v_t}({v_rt})=='table' then {v_rt}[{lua_quote(t)}]=true end "
        f"if type(_G)=='table' then _G[{lua_quote(t)}]=true end"
        for t in pool_tags
    ]
    flattened_reg = flatten_control_flow(reg_statements, v_t)

    # Filler
    filler = "".join(build22kBlock(pool_tags, v_t, v_rt) for _ in range(max(1, repeat_22k)))

    # Capa final: state machine sin XOR
    payload_layer = build_payload_layer(src, v_ch, v_by)

    final = (
        f"{bootstrap}"
        f"{watermark} "
        f"{executor_gate} "
        f"{env_logger} "
        f"{anti_dump} "
        f"{flattened_reg} "
        f"{extra} "
        f"{filler} "
        f"{anti_tamper} "
        f"{payload_layer}"
    )

    wrapped = wrap_final_code(minify(final), pool_tags)
    result = HEADER + wrapped
    validate_generated_lua(result)
    return result

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("input", nargs="?")
    ap.add_argument("-o", "--output", default="full_obf.lua")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--repeat-22k", type=int, default=2)
    ap.add_argument("--heartbeat-demo", action="store_true")
    args, _ = ap.parse_known_args()

    try:
        if args.heartbeat_demo or not args.input:
            src = HEARTBEAT_TEMPLATE
        else:
            with open(args.input, encoding="utf-8") as f:
                src = f.read()
        out = obfuscate(src, seed=args.seed, repeat_22k=args.repeat_22k)
        with open(args.output, "w", encoding="utf-8") as f:
            f.write(out)
        print(f"[OK] {len(src)} -> {len(out)} bytes -> {args.output}")
    except Exception as e:
        print(f"[ERR] {e}", file=sys.stderr)
        return 1
    return 0

if __name__ == "__main__":
    sys.exit(main())
