#!/usr/bin/env python3
# full_obf_v3.py — Luraph-style + 25ms anti-tamper + no-XOR VM
import re, random, argparse, sys

HEADER = "-- [[ protected // luraph-style // 25ms anti-tamper // executor-only ]]\n"
BASE36 = "0123456789abcdefghijklmnopqrstuvwxyz"
POOL_COUNT = 8
ANCHOR_SYMBOLS = list("@#$%&*+-=!?~^<>|/\\:;")

# ══════════ 25MS ANTI-TAMPER — fuente exacta ══════════
ANTI_TAMPER_25MS = r'''
local env = getfenv and getfenv() or _ENV
local AntiTamper = {}
local failures = {}

local function resetFailures()
	for i = #failures, 1, -1 do
		failures[i] = nil
	end
end

local function fail(name, detail)
	if detail ~= nil then
		failures[#failures + 1] = string.format("%s: %s", name, tostring(detail))
	else
		failures[#failures + 1] = name
	end
end

local function expectOk(name, fn)
	local ok, result = pcall(fn)
	if not ok then
		fail(name, result)
		return false, result
	end
	return true, result
end

local function expectError(name, fn)
	local ok, result = pcall(fn)
	if ok then
		fail(name, "expected an error, but call succeeded")
		return false
	end
	return true, result
end

local function destroyIfInstance(obj)
	if typeof(obj) == "Instance" then
		pcall(function()
			obj:Destroy()
		end)
	end
end

local function installMarker()
	pcall(function()
		local genv = getgenv and getgenv()
		if type(genv) == "table" then
			genv["25ms was here :)"] = function()
			end
		end
	end)
end

local function getLoader()
	local loader = loadstring or load
	if type(loader) == "function" then
		return loader
	end
	return nil
end

local function getPcallErrorLine(loader, source)
	local okCompile, chunkOrErr = pcall(loader, source)
	if not okCompile or type(chunkOrErr) ~= "function" then
		return nil, "compile failed"
	end
	local okRun, pcallOk, pcallErr = pcall(chunkOrErr)
	if not okRun then
		return nil, "chunk crashed before returning"
	end
	if pcallOk ~= false then
		return nil, "expected inner pcall to fail"
	end
	local line = tonumber(tostring(pcallErr):match(":(%d+):"))
	if not line then
		return nil, "could not parse line from error"
	end
	return line
end

local function checkLoaderFingerprint()
	local loader = getLoader()
	if not loader then
		return true
	end
	local line1, err1 = getPcallErrorLine(loader, [[
return pcall(function()
	return 1 / "abc"
end)
]])
	local line2, err2 = getPcallErrorLine(loader, [[

return pcall(function()
	return 1 / "abc"
end)
]])
	if not line1 then
		fail("loader fingerprint", err1)
		return false
	end
	if not line2 then
		fail("loader fingerprint", err2)
		return false
	end
	if line2 ~= line1 + 1 then
		fail("loader fingerprint", string.format("unexpected line delta (%d -> %d)", line1, line2))
		return false
	end
	return true
end

local function checkDebugApi()
	local infoFn = debug and (debug.getinfo or debug.info)
	if type(infoFn) ~= "function" then
		fail("debug api", "debug.getinfo/debug.info missing")
		return false
	end
	return expectOk("debug api", function()
		local probe = function()
			return true
		end
		local result = infoFn(probe, "f")
		if result == nil then
			error("debug api returned nil")
		end
	end)
end

local function checkTaskApi()
	expectError("task.spawn(table)", function()
		task.spawn({})
	end)
	expectOk("task.delay(function)", function()
		local ran = false
		local ev = Instance.new("BindableEvent")
		task.delay(0, function()
			ran = true
			ev:Fire()
		end)
		ev.Event:Wait()
		ev:Destroy()
		if not ran then
			error("delay callback never ran")
		end
	end)
end

local function checkRobloxApiSurface()
	expectError("invalid workspace member call", function()
		return workspace["subgmaballshaha"](workspace)
	end)
	expectError("invalid DataModel member access", function()
		return game["__definitely_not_a_real_member__"](game)
	end)
	expectOk("fake service lookup", function()
		local service = game:FindFirstChild("__DefinitelyNotARealService__")
		if service ~= nil then
			error("fake service unexpectedly exists")
		end
	end)
	expectOk("fake class lookup", function()
		local obj = workspace:FindFirstChildOfClass("__DefinitelyNotARealClass__")
		if obj ~= nil then
			error("fake class unexpectedly exists")
		end
	end)
	expectOk("workspace children count", function()
		local children = workspace:GetChildren()
		local count = #children
		local s = tostring(count)
		local n = tonumber(s)
		if type(count) ~= "number" or type(s) ~= "string" or type(n) ~= "number" then
			error("children count conversion failed")
		end
	end)
	expectOk("Instance.new(Part)", function()
		local p1 = Instance.new("Part")
		local p2 = Instance.new("Part")
		destroyIfInstance(p1)
		destroyIfInstance(p2)
	end)
end

local function checkProxyMetatable()
	if type(newproxy) ~= "function" then
		return true
	end
	return expectOk("proxy/metatable", function()
		local proxy = newproxy(true)
		local mt = getmetatable(proxy)
		if type(mt) ~= "table" then
			error("proxy metatable missing")
		end
		local backing = {
			Name = "probe",
		}
		mt.__index = backing
		mt.__len = function()
			return 1000159
		end
		mt.__metatable = false
		if proxy.Name ~= "probe" then
			error("__index probe failed")
		end
		if #proxy ~= 1000159 then
			error("__len probe failed")
		end
	end)
end

function AntiTamper.Run()
	resetFailures()
	installMarker()
	checkLoaderFingerprint()
	checkDebugApi()
	checkTaskApi()
	checkRobloxApiSurface()
	checkProxyMetatable()
	return #failures == 0, failures
end

return AntiTamper
'''

# ══════════ helpers ══════════
def rname(used=None):
    while True:
        c = "_" + random.choice("abcdefghijklmnopqrstuvwxyz") \
            + "".join(random.choice(BASE36) for _ in range(random.randint(2, 4))) \
            + str(random.randint(10, 999))
        if not used or c not in used:
            if used is not None: used.add(c)
            return c

def lua_quote(s):
    esc = s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\r", "")
    return '"' + esc + '"'

def lua_byte_str(bs):
    return '"' + "".join("\\" + str(b).zfill(3) for b in bs) + '"'

def _decode_lua_string_literal(val):
    if len(val) < 2 or val[0] not in ('"', "'") or val[-1] != val[0]: return None
    body = val[1:-1]; out = []; i, n = 0, len(body)
    esc_map = {"a": "\a", "b": "\b", "f": "\f", "n": "\n", "r": "\r",
               "t": "\t", "v": "\v", "\\": "\\", '"': '"', "'": "'"}
    while i < n:
        ch = body[i]
        if ch != "\\": out.append(ch); i += 1; continue
        i += 1
        if i >= n: return None
        esc = body[i]
        if esc in esc_map: out.append(esc_map[esc]); i += 1
        elif esc.isdigit():
            digits = esc; i += 1
            while i < n and len(digits) < 3 and body[i].isdigit(): digits += body[i]; i += 1
            v = int(digits)
            if v > 255: return None
            out.append(chr(v))
        else: out.append(esc); i += 1
    return "".join(out)

def compress_long_strings(code):
    """Convierte [[...]] y [=[...]=] a "..." con \\n escapes (una sola linea)."""
    def repl(m):
        body = m.group(2)
        body = body.replace("\r\n", "\n").replace("\r", "\n")
        if body.startswith("\n"): body = body[1:]
        out = []
        for ch in body:
            if ch == "\\": out.append("\\\\")
            elif ch == '"': out.append('\\"')
            elif ch == "\n": out.append("\\n")
            else: out.append(ch)
        return '"' + "".join(out) + '"'
    return re.sub(r'\[(=*)\[(.*?)\]\1\]', repl, code, flags=re.DOTALL)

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
                    if j != -1: t.append(("cmt", code[i:j + len(close)])); i = j + len(close); continue
            j = code.find("\n", i)
            if j == -1: t.append(("cmt", code[i:])); i = n
            else: t.append(("cmt", code[i:j])); i = j
        elif c in ('"', "'"):
            q = c; j = i + 1
            while j < n:
                if code[j] == "\\": j += 2; continue
                if code[j] == q: break
                j += 1
            t.append(("str", code[i:min(j + 1, n)])); i = min(j + 1, n)
        elif c == "[":
            m = re.match(r'\[(=*)\[', code[i:])
            if m:
                eq = m.group(1); close = "]" + eq + "]"
                j = code.find(close, i + len(m.group(0)))
                if j != -1: t.append(("str", code[i:j + len(close)])); i = j + len(close); continue
            t.append(("sym", c)); i += 1
        elif c.isspace(): t.append(("ws", c)); i += 1
        elif c.isdigit():
            j = i; dot = False
            while j < n and (code[j].isdigit() or (code[j] == "." and not dot and j + 1 < n and code[j + 1].isdigit())):
                if code[j] == ".": dot = True
                j += 1
            if j < n and code[j] in ("e", "E"):
                j += 1
                if j < n and code[j] in ("+", "-"): j += 1
                while j < n and code[j].isdigit(): j += 1
            t.append(("num", code[i:j])); i = j
        elif c.isalnum() or c == "_":
            j = i
            while j < n and (code[j].isalnum() or code[j] == "_"): j += 1
            t.append(("ident", code[i:j])); i = j
        else: t.append(("sym", c)); i += 1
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
    m = random.randint(0, 2)
    if m == 0:
        a = random.randint(10, 999); return f"({a}-{a - n})"
    if m == 1:
        k = random.randint(2, 9); r = n % k; q = (n - r) // k
        return f"({q}*{k}+{r})" if r else f"({q}*{k})"
    d = random.randint(1, 250); return f"({n + d}-{d})"

def opaque_pred():
    return f"({random.randint(1, 99)}*0==0)"

def frag_str_no_xor(s):
    raw = s.encode("utf-8")
    if not raw: return "''"
    chunks = []
    for b in raw:
        m = random.randint(0, 2)
        if m == 0:
            d = random.randint(1, 35); chunks.append(f"({b + d}-{d})")
        elif m == 1:
            k = random.randint(2, 4); r = b % k; q = b // k
            chunks.append(f"({q}*{k}+{r})" if r else f"({q}*{k})")
        else:
            d1 = random.randint(1, 15); d2 = random.randint(1, 15)
            chunks.append(f"({b + d1 + d2}-{d1}-{d2})")
    return f"string.char({','.join(chunks)})"

def generate_pool_tag():
    return "[pool.a.d.d." + "".join(random.choice(ANCHOR_SYMBOLS) for _ in range(6)) + "]"

# ══════════ renombrado / strings / macros ══════════
def obfuscate_identifiers(code, protected):
    kws = {"and", "break", "do", "else", "elseif", "end", "false", "for", "function",
           "if", "in", "local", "nil", "not", "or", "repeat", "return", "then", "true",
           "until", "while", "pcall", "xpcall", "type", "math", "string", "table",
           "bit32", "game", "task", "loadstring", "load", "getfenv", "getgenv",
           "setfenv", "debug", "ipairs", "pairs", "next", "tostring", "rawget", "rawset",
           "setmetatable", "getmetatable", "typeof", "coroutine", "buffer", "utf8",
           "os", "Instance", "workspace", "clonefunction", "hookfunction",
           "collectgarbage", "gethui", "UDim2", "Color3", "Vector3", "Vector2",
           "CFrame", "Random", "Enum", "_G", "select", "error", "_ENV"}
    kws.update(protected)
    tokens = tokenize(code); locals_ = set(); used = set(kws)
    for idx, (kind, val) in enumerate(tokens):
        if kind == "ident" and val == "local":
            j = idx + 1
            while j < len(tokens) and tokens[j][0] == "ws": j += 1
            if j < len(tokens) and tokens[j][0] == "ident" and tokens[j][1] == "function":
                j += 1
                while j < len(tokens) and tokens[j][0] == "ws": j += 1
                if j < len(tokens) and tokens[j][0] == "ident":
                    v = tokens[j][1]
                    if v not in kws and len(v) > 1: locals_.add(v)
            else:
                while j < len(tokens):
                    if tokens[j][0] == "ident":
                        v = tokens[j][1]
                        if v not in kws and len(v) > 1: locals_.add(v)
                        j += 1
                        while j < len(tokens) and tokens[j][0] == "ws": j += 1
                        if j < len(tokens) and tokens[j][0] == "sym" and tokens[j][1] == ",":
                            j += 1
                            while j < len(tokens) and tokens[j][0] == "ws": j += 1
                            continue
                    break
    mapping = {v: rname(used) for v in sorted(locals_)}
    if not mapping: return code
    out = []
    for idx, (kind, val) in enumerate(tokens):
        if kind == "ident" and val in mapping:
            prev = ""
            for p in range(idx - 1, -1, -1):
                if tokens[p][0] not in ("ws", "cmt"): prev = tokens[p][1]; break
            if prev not in (".", ":"): out.append(mapping[val]); continue
        out.append(val)
    return "".join(out)

def obfuscate_strings_and_numbers(code, encrypt_strings=True, obfuscate_nums=True):
    tokens = tokenize(code); out = []
    for idx, (kind, val) in enumerate(tokens):
        if kind == "str" and encrypt_strings:
            nxt = ""
            for ni in range(idx + 1, len(tokens)):
                if tokens[ni][0] not in ("ws", "cmt"): nxt = tokens[ni][1]; break
            prv = ""
            for pi in range(idx - 1, -1, -1):
                if tokens[pi][0] not in ("ws", "cmt"): prv = tokens[pi][1]; break
            if prv == "[" and nxt == "]" and val.startswith("[["): out.append(val); continue
            dec = _decode_lua_string_literal(val)
            if dec is not None and 0 < len(dec) <= 200:
                out.append(frag_str_no_xor(dec)); continue
            out.append(val)
        elif kind == "num" and obfuscate_nums:
            prv = ""
            for pi in range(idx - 1, -1, -1):
                if tokens[pi][0] not in ("ws", "cmt"): prv = tokens[pi][1]; break
            if "." not in val and val.isdigit() and prv not in (".", ":"):
                n = int(val)
                if 0 <= n <= 5000: out.append(obf_number(n)); continue
            out.append(val)
        else: out.append(val)
    return "".join(out)

def strip_luavm_macros(code):
    prev = None
    while prev != code:
        prev = code
        code = re.sub(r"\bLUAVM_STRING\s*\(\s*((?:\"[^\"]*\"|'[^']*'|[^()]+))\s*\)", r"\1", code)
        code = re.sub(r"\bLUAVM_NO_VIRTUALIZE\s*\(\s*(function\b.*?\bend)\s*\)", r"\1", code, flags=re.DOTALL)
    code = re.sub(r"^\s*local\s+\w+\s*=\s*require\s*\([^)]*macros[^)]*\)\s*;?\s*$", "", code, flags=re.MULTILINE)
    code = re.sub(r"\b\w+\s*\.\s*install\s*\(\s*(?:_ENV|getfenv\s*\(\s*\)|environment|env)\s*\)\s*;?", "", code)
    return code

def apply_moonveil_style_macros(code):
    code = re.sub(r"\b(?:MS|MV)_OMIT\s*\([^)]*\)\s*;?", "", code)
    code = re.sub(r"\b(?:MS|MV)_OMIT\b[^\n]*", "", code)
    code = re.sub(r"\b(?:MS|MV)_CRASH\s*\(\s*\)", "return", code)
    code = re.sub(r"\b(?:MS|MV)_LINE\s*\(\s*\)",
                  lambda m: obf_number(code[:m.start()].count("\n") + 1), code)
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
        d = _decode_lua_string_literal(m.group(1).strip())
        return frag_str_no_xor(d) if d is not None else "''"
    code = re.sub(r"\b(?:MS|MV)_(?:VAULT|ENC_STR|FRAG_STR)\s*\(\s*([^)]+)\s*\)", _frag, code)
    code = re.sub(r"\b(?:MS|MV)_(?:SELF_DESTRUCT|CHECK|ASSUME)\s*\(\s*([^)]+)\s*\)",
                  lambda m: f"if not ({m.group(1).strip()}) then return end", code)
    code = re.sub(r"\b(?:MS|MV)_JUNK\s*\(\s*(\d+)\s*\)",
                  lambda m: " ".join(f"local _{rname()}={random.randint(1,9999)}" for _ in range(int(m.group(1)))), code)
    code = re.sub(r"\b(?:MS|MV)_FAKE_BRANCH\b",
                  lambda m: f"if {opaque_pred()} then local _x={random.randint(1,99)} _x=_x end", code)
    code = re.sub(r"\b(?:MS|MV)_WATERMARK\b", lua_quote(rname()), code)
    code = re.sub(r"\b(?:MS|MV)_(?:INLINE|VM|CFF|COMPRESS|OBFUSCATED|SHIELD|SPLIT)\s*\(\s*([^)]*)\s*\)",
                  lambda m: m.group(1).strip() if m.group(1).strip() else "", code)
    code = re.sub(r"\bATTRIBUTE\s*\([^)]*\)", "", code)
    return code

# ══════════ bootstrap ══════════
def build_bootstrap_helpers(v_t, v_ch, v_by, v_rp, v_tc, v_ti, v_rt, v_dt):
    return (
        f"local {v_t}=type "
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

# ══════════ gates ══════════
def build_executor_gate():
    f_s, f_t = rname(), rname(); pk = "_" + rname(); pv = random.randint(10000, 99999)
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
    body = f"local {f_s},{f_t}=0,0 local _c=function(f) {f_t}={f_t}+1 local ok,r=pcall(f) if ok and r then {f_s}={f_s}+1 end end "
    for c in checks: body += f"_c({c}) "
    return body + f"if {f_s}<9 then return end "

def build_25ms_anti_tamper():
    """Integra el anti-tamper 25ms EXACTO, comprimido a una sola linea."""
    compressed = compress_long_strings(ANTI_TAMPER_25MS)
    minified = minify(compressed)
    v_mod = rname()
    v_ok = rname()
    return (
        f"local {v_mod}=(function() {minified} end)() "
        f"local {v_ok}={v_mod}.Run() "
        f"if not {v_ok} then return end "
    )

def build_anti_env_logger():
    f_ok = rname()
    return f"""do local {f_ok}=true
local function _clean(fn) if type(fn)~="function" then return false end local ok,s=pcall(tostring,fn) if not ok or type(s)~="string" then return false end return s:match("^function: 0x")~=nil or s:match("^function: builtin")~=nil or s:match("^function: <")~=nil end
if type(print)=="function" and not _clean(print) then {f_ok}=false end
if type(warn)=="function" and not _clean(warn) then {f_ok}=false end
if type(pcall)=="function" and not _clean(pcall) then {f_ok}=false end
if type(getgenv)=="function" and type(getmetatable)=="function" then local ok,e=pcall(getgenv) if ok and type(e)=="table" then local ok2,mt=pcall(getmetatable,e) if ok2 and type(mt)=="table" and (mt.__index~=nil or mt.__newindex~=nil) then {f_ok}=false end end end
if type(debug)=="table" and type(debug.gethook)=="function" then local ok,hk=pcall(debug.gethook) if ok and hk~=nil then {f_ok}=false end end
if type(debug)=="table" and type(debug.getupvalue)=="function" and type(loadstring)=="function" then local ok,n=pcall(debug.getupvalue,loadstring,1) if ok and type(n)=="string" and #n>0 then {f_ok}=false end end
if not {f_ok} then return end end"""

def build_anti_dump():
    f_ok, f_d = rname(), rname()
    return f"""do local {f_ok}=true
if type(string)=="table" and type(string.dump)=="function" then local {f_d}=function() return 1 end local ok,r=pcall(string.dump,{f_d}) if not ok or type(r)~="string" or #r<10 then {f_ok}=false end end
if not {f_ok} then return end end"""

def build_watermark():
    t, v = rname(), rname()
    return f'local {t}="{rname()}{random.randint(100000, 999999)}" local {v}={t}:len()+{t}:byte(1) '

def build_anti_tamper_core(pool_list_lua):
    ff, fp, fr = rname(), rname(), rname()
    fs, fc, fh = rname(), rname(), rname()
    ck1, ck2, ck3 = [rname() for _ in range(3)]
    s_hook = frag_str_no_xor("^function: 0x0000")
    s_cat = frag_str_no_xor("cat")
    s_junk = frag_str_no_xor("x9z_corrupt")
    return f"""local {ff}=false local {fp}={pool_list_lua} local {fr}=nil
if type(getgenv)=='function' then local _ok,_gv=pcall(getgenv) if _ok and type(_gv)=='table' then {fr}=_gv end end
if type({fr})~='table' then {fr}=_G end
local function {fs}(fn,...) if type(fn)~='function' then return false,nil end if type(pcall)=='function' then return pcall(fn,...) end return true,fn(...) end
local function {fc}() {ff}=true if type({fp})=='table' then for k in pairs({fp}) do {fp}[k]={s_junk} end for _,key in ipairs({fp}) do if type(key)=='string' then if type({fr})=='table' then {fr}[key]=nil end if type(_G)=='table' then _G[key]=nil end end end end end
local function {fh}(key) if type({fr})=='table' and {fr}[key]==true then return true end if type(_G)=='table' and _G[key]==true then return true end return false end
local function {ck1}() if {ff} then return end if type({fp})~='table' or #{fp}<8 then {fc}() return end for _,k in ipairs({fp}) do if not {fh}(k) then {fc}() return end end end
local function {ck2}() if {ff} then return end if type(type)~='function' or type(pcall)~='function' or type(tostring)~='function' then {fc}() return end if type(string)~='table' or type(string.char)~='function' then {fc}() return end if type(math)~='table' or type(math.floor)~='function' then {fc}() return end if math.floor(1.5)~=1 or string.len({s_cat})~=3 then {fc}() end end
local function {ck3}() if {ff} then return end for _,fn in ipairs({{print,warn,error,loadstring,load}}) do if type(fn)=='function' and type(tostring)=='function' then local o,s={fs}(tostring,fn) if o and type(s)=='string' and s:match({s_hook}) then {fc}() return end end end if type(debug)=='table' and type(debug.gethook)=='function' then local ok,hk={fs}(debug.gethook) if ok and hk~=nil then {fc}() return end end end
{ck1}() {ck2}() {ck3}()
if {ff} then return end"""

# ══════════ VM payload NO-XOR ══════════
def build_payload_layer(payload, v_ch, v_by):
    raw = payload.encode("utf-8")
    if not raw: raw = b"-- empty\n"
    num_decoys = 4 if len(raw) > 20000 else random.randint(4, 6)
    total = num_decoys + 1
    real_pos = random.randint(1, total)
    wrong_pos = (real_pos % total) + 1

    shift_real = random.randint(1, 254)
    rotate_real = random.randint(1, max(1, len(raw) - 1))
    rotated = raw[rotate_real:] + raw[:rotate_real]
    enc_real = bytes((b + shift_real + i) % 256 for i, b in enumerate(rotated))

    lists = [enc_real]; shifts = [shift_real]; rotates = [rotate_real]
    for _ in range(num_decoys):
        dr = bytes(random.randint(0, 255) for _ in range(len(raw)))
        sh = random.randint(1, 254)
        ro = random.randint(0, max(0, len(raw) - 1))
        rr = dr[ro:] + dr[:ro]
        en = bytes((b + sh + i) % 256 for i, b in enumerate(rr))
        lists.append(en); shifts.append(sh); rotates.append(ro)

    order = list(range(total)); random.shuffle(order)
    lists = [lists[i] for i in order]
    shifts = [shifts[i] for i in order]
    rotates = [rotates[i] for i in order]
    real_idx = order.index(0)

    lists_lua = "{" + ",".join(lua_byte_str(e) for e in lists) + "}"
    shifts_lua = "{" + ",".join(str(s) for s in shifts) + "}"
    rotates_lua = "{" + ",".join(str(r) for r in rotates) + "}"

    n1 = random.randint(100, 9999); n2 = random.randint(100, 9999)
    n3 = ((real_pos - 1 - n1 * n2) % total) + random.randint(1, 20) * total
    idx_expr = f"(({n1}*{n2}+{n3})%{total})+1"

    v_l, v_s, v_r, v_idx = rname(), rname(), rname(), rname()
    v_ok, v_out, v_enc, v_sh, v_ro, v_i, v_b = [rname() for _ in range(7)]
    v_ld, v_fn, v_o, v_N = rname(), rname(), rname(), rname()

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

    code = (f"local {v_l}={lists_lua} local {v_s}={shifts_lua} local {v_r}={rotates_lua} "
            f"local {v_idx}={idx_expr} local {v_ok}=true ")
    for chk in checks:
        code += f"if not {chk} then {v_ok}=false {v_idx}={wrong_pos} end "

    code += (f"local {v_out}='' local {v_enc}={v_l}[{v_idx}] local {v_sh}={v_s}[{v_idx}] local {v_ro}={v_r}[{v_idx}] "
             f"if type({v_enc})=='string' and type({v_sh})=='number' and type({v_ro})=='number' then "
             f"local {v_N}=#{v_enc} local {v_i}={v_N}-{v_ro} "
             f"for k=1,{v_N} do {v_i}=({v_i}%{v_N})+1 "
             f"{v_b}=(({v_by}({v_enc},{v_i})-{v_sh}-(k-1))%256) "
             f"{v_out}={v_out}..{v_ch}({v_b}) end end "
             f"{v_l}=nil {v_s}=nil {v_r}=nil {v_enc}=nil {v_sh}=nil {v_ro}=nil ")
    code += (f"if {v_ok} and #{v_out}>0 then "
             f"local {v_ld}=(type(loadstring)=='function' and loadstring) or (type(load)=='function' and load) or nil "
             f"if {v_ld} then local {v_o},{v_fn}=pcall({v_ld},{v_out}) "
             f"if {v_o} and type({v_fn})=='function' then {v_out}=nil {v_ld}=nil pcall({v_fn}) end end end ")
    return code

# ══════════ filler + CFG ══════════
def build22kBlock(pool_tags, v_t, v_rt):
    tbl = rname(); soup = [f"local {tbl}={{}}"]
    while len("".join(soup)) < 2880:
        tag = lua_quote(random.choice(pool_tags)); v = rname(); k = random.randint(1, 9999)
        sval = "".join(random.choice(BASE36) for _ in range(random.randint(14, 34)))
        guard = f"if {v_t}({v_rt})=='table' and {v_rt}[{tag}]~=true then return end "
        soup.append(f"if {opaque_pred()} then {guard}local {v}='{sval}' {tbl}[{k}]={v} end ")
    soup.append(f"{tbl}=nil ")
    return "".join(soup)

def flatten_control_flow(statements, v_t):
    if not statements: return ""
    s, d, f = rname(), rname(), rname()
    states = [random.randint(1000, 99999) for _ in range(len(statements) + 1)]
    idxs = list(range(len(statements))); random.shuffle(idxs)
    end = states[-1]; m = {}
    for pos, si in enumerate(idxs):
        m[states[pos]] = (statements[si], states[pos + 1] if pos + 1 < len(idxs) else end)
    entries = [f"[{sid}]=function() {stmt} {s}={nxt} end" for sid, (stmt, nxt) in m.items()]
    return (f"local {s}={states[0]} local {d}={{{','.join(entries)}}} "
            f"while {s}~={end} do local {f}={d}[{s}] if {v_t}({f})=='function' then {f}() else {s}={end} end end {d}=nil ")

def get_extra_protections(pool_tags):
    s_mt = frag_str_no_xor("locked"); s_chk = frag_str_no_xor("a")
    checks = "\n".join(
        f'if type(getgenv)=="function" then local _o,_g=pcall(getgenv) if _o and type(_g)=="table" and _g[{lua_quote(t)}]~=true and (type(_G)~="table" or _G[{lua_quote(t)}]~=true) then return end end'
        for t in pool_tags
    )
    return f"""if type(pcall)=="function" then pcall(function()
{checks}
if math.floor(1.5)~=1 then return end
if string.len({s_chk})~=1 then return end
local t=setmetatable({{}},{{__metatable={s_mt}}})
if getmetatable(t)~={s_mt} then return end
end) end"""

# ══════════ wrapper + validacion ══════════
def wrap_final_code(code, pool_tags):
    v_fn, v_run, v_g, v_init, v_chk = [rname() for _ in range(5)]
    v_root, v_gv = rname(), rname()
    g_key = frag_str_no_xor("_G"); gv_key = frag_str_no_xor("getgenv")
    hk_pat = frag_str_no_xor("^function: 0x0000")
    pool_init = " ".join(
        f"if type({v_root})=='table' then {v_root}[{lua_quote(t)}]=true end if type(_G)=='table' then _G[{lua_quote(t)}]=true end "
        for t in pool_tags)
    pool_checks = " ".join(
        f"if (type({v_root})~='table' or {v_root}[{lua_quote(t)}]~=true) and (type(_G)~='table' or _G[{lua_quote(t)}]~=true) then return false end "
        for t in pool_tags)
    resolve = (f"local {v_root}=nil local {v_gv}=(type(getgenv)=='function' and getgenv) or nil "
               f"if type({v_gv})=='function' then local _o,_g=pcall({v_gv}) if _o and type(_g)=='table' then {v_root}=_g end end "
               f"if type({v_root})~='table' then {v_root}=(type(_G)=='table' and type(_G[{g_key}])=='table' and _G[{g_key}]) or _G end ")
    wrapper = (f"local {v_g}=false "
               f"local function {v_init}() {resolve} {pool_init} end "
               f"local function {v_chk}() {resolve} {pool_checks} "
               f"if type(debug)=='table' and type(debug.gethook)=='function' then local _o,_h=pcall(debug.gethook) if _o and _h~=nil then return false end end "
               f"if type(print)=='function' and type(tostring)=='function' then local _o,_p=pcall(tostring,print) if _o and type(_p)=='string' and _p:match({hk_pat}) then return false end end "
               f"return true end "
               f"local function {v_fn}() if {v_g} then return end {v_g}=true {v_init}() if not {v_chk}() then return end {code} end "
               f"local {v_run}=function() if type({v_fn})=='function' then return {v_fn}() end end "
               f"if type({v_run})=='function' then {v_run}() end")
    return minify(wrapper)

def validate_generated_lua(code):
    dp = db = dc = 0
    for k, v in tokenize(code):
        if k == "sym":
            if v == "(": dp += 1
            elif v == ")": dp -= 1
            elif v == "[": db += 1
            elif v == "]": db -= 1
            elif v == "{": dc += 1
            elif v == "}": dc -= 1
    if dp or db or dc: raise ValueError(f"Unbalanced: ()={dp} []={db} {{}}={dc}")

# ══════════ orchestrator ══════════
def obfuscate(src, seed=0, repeat_22k=2):
    if not src: src = 'print("empty")'
    random.seed(seed)
    v_t, v_ch, v_by, v_rp, v_tc, v_ti, v_rt, v_dt = [rname() for _ in range(8)]
    pool_tags = [generate_pool_tag() for _ in range(POOL_COUNT)]
    pool_list_lua = "{" + ",".join(lua_quote(t) for t in pool_tags) + "}"

    # 1. Strip macros
    src = strip_luavm_macros(src)
    src = apply_moonveil_style_macros(src)
    # 2. Compress long strings, minify, rename, obfuscate
    src = compress_long_strings(src)
    src = minify(src)
    protected = {v_t, v_ch, v_by, v_rp, v_tc, v_ti, v_rt, v_dt}
    src = obfuscate_identifiers(src, protected)
    src = obfuscate_strings_and_numbers(src, encrypt_strings=True, obfuscate_nums=True)

    # 3. Layers
    bootstrap = build_bootstrap_helpers(v_t, v_ch, v_by, v_rp, v_tc, v_ti, v_rt, v_dt)
    exec_gate = minify(build_executor_gate())
    at25ms = build_25ms_anti_tamper()       # ← NUEVO: 25ms anti-tamper (comprimido)
    env_log = minify(build_anti_env_logger())
    anti_dump = minify(build_anti_dump())
    watermark = minify(build_watermark())
    anti_tamper = minify(build_anti_tamper_core(pool_list_lua))
    extra = minify(get_extra_protections(pool_tags))
    reg_stmts = [
        f"if {v_t}({v_rt})=='table' then {v_rt}[{lua_quote(t)}]=true end if type(_G)=='table' then _G[{lua_quote(t)}]=true end"
        for t in pool_tags
    ]
    flatten_reg = flatten_control_flow(reg_stmts, v_t)
    filler = "".join(build22kBlock(pool_tags, v_t, v_rt) for _ in range(max(1, repeat_22k)))
    payload_layer = build_payload_layer(src, v_ch, v_by)

    # 4. Pipeline: gate → 25ms anti-tamper → env → dump → pools → filler → tamper → payload
    final = (bootstrap + watermark + exec_gate + at25ms + env_log + anti_dump +
             flatten_reg + extra + filler + anti_tamper + payload_layer)
    wrapped = wrap_final_code(minify(final), pool_tags)
    result = HEADER + wrapped
    validate_generated_lua(result)
    return result

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("input", nargs="?"); ap.add_argument("-o", "--output", default="out.lua")
    ap.add_argument("--seed", type=int, default=0); ap.add_argument("--repeat-22k", type=int, default=2)
    ap.add_argument("--heartbeat-demo", action="store_true")
    args, _ = ap.parse_known_args()
    try:
        if args.heartbeat_demo or not args.input:
            src = 'local RunService=game:GetService("RunService") local n=0 local c c=RunService.Heartbeat:Connect(function() n=n+1 if n>=5 then c:Disconnect() end end)'
        else:
            with open(args.input, encoding="utf-8") as f: src = f.read()
        out = obfuscate(src, seed=args.seed, repeat_22k=args.repeat_22k)
        with open(args.output, "w", encoding="utf-8") as f: f.write(out)
        print(f"[OK] {len(src)} -> {len(out)} bytes")
    except Exception as e:
        print(f"[ERR] {e}", file=sys.stderr); return 1
    return 0

if __name__ == "__main__":
    sys.exit(main())
