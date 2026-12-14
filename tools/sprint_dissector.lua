-- tools/sprint_dissector.lua  --  Wireshark dissector for the SPRINT header.
--
-- Load with:   wireshark -X lua_script:tools/sprint_dissector.lua
-- or copy the file into your Wireshark "Personal Lua Plugins" folder
-- (Help > About Wireshark > Folders).  UDP port 5000 is decoded as SPRINT;
-- use "Decode As..." for other ports.  Filter examples:
--     sprint.type == 2            all INPUT packets
--     sprint.ack_bits != 0xffffffff   packets whose ack window shows a loss

local sprint = Proto("sprint", "SPRINT game protocol")

local types = {
  [0] = "CONNECT", [1] = "ACCEPT", [2] = "INPUT", [3] = "SNAPSHOT",
  [4] = "PING", [5] = "DISCONNECT", [6] = "EVENT",
}

local f_magic    = ProtoField.uint8 ("sprint.magic",    "Magic",          base.HEX)
local f_version  = ProtoField.uint8 ("sprint.version",  "Version",        base.DEC, nil, 0xF0)
local f_type     = ProtoField.uint8 ("sprint.type",     "Type",           base.DEC, types, 0x0F)
local f_seq      = ProtoField.uint16("sprint.seq",      "Sequence",       base.DEC)
local f_ack      = ProtoField.uint16("sprint.ack",      "Ack",            base.DEC)
local f_ack_bits = ProtoField.uint32("sprint.ack_bits", "Ack bitfield",   base.HEX)
local f_tick     = ProtoField.uint16("sprint.tick",     "Tick",           base.DEC)
-- INPUT
local f_k        = ProtoField.uint8 ("sprint.k",        "K (inputs repeated)", base.DEC)
local f_first    = ProtoField.uint16("sprint.first_seq","First input seq", base.DEC)
local f_buttons  = ProtoField.uint8 ("sprint.buttons",  "Buttons",        base.HEX)
-- SNAPSHOT
local f_lp       = ProtoField.uint16("sprint.last_processed", "Last processed input", base.DEC)
local f_base     = ProtoField.uint16("sprint.baseline", "Baseline tick (0xFFFF = full)", base.HEX)
local f_nplayers = ProtoField.uint8 ("sprint.n_players","Changed players", base.DEC)
local f_nremoved = ProtoField.uint8 ("sprint.n_removed","Removed players", base.DEC)
local f_norbs    = ProtoField.uint8 ("sprint.n_orbs",   "Changed orbs",   base.DEC)
local f_nrel     = ProtoField.uint8 ("sprint.n_reliable","Reliable messages", base.DEC)
local f_name     = ProtoField.string("sprint.name",     "Player name")
local f_pid      = ProtoField.uint8 ("sprint.player_id","Player id",      base.DEC)

sprint.fields = { f_magic, f_version, f_type, f_seq, f_ack, f_ack_bits, f_tick,
                  f_k, f_first, f_buttons, f_lp, f_base, f_nplayers, f_nremoved,
                  f_norbs, f_nrel, f_name, f_pid }

local function reliable_block(buf, off, tree)
  if off >= buf:len() then return off end
  local n = buf(off, 1):uint()
  local t = tree:add(f_nrel, buf(off, 1))
  off = off + 1
  for i = 1, n do
    local mid = buf(off, 2):uint()
    local len = buf(off + 2, 1):uint()
    t:add(buf(off, 3 + len), string.format("msg #%d (%d bytes)", mid, len))
    off = off + 3 + len
  end
  return off
end

function sprint.dissector(buf, pinfo, tree)
  if buf:len() < 12 or buf(0, 1):uint() ~= 0x53 then return 0 end
  pinfo.cols.protocol = "SPRINT"
  local ptype = bit.band(buf(1, 1):uint(), 0x0F)
  local t = tree:add(sprint, buf(), "SPRINT, " .. (types[ptype] or "?"))
  t:add(f_magic, buf(0, 1)); t:add(f_version, buf(1, 1)); t:add(f_type, buf(1, 1))
  t:add(f_seq, buf(2, 2));   t:add(f_ack, buf(4, 2));     t:add(f_ack_bits, buf(6, 4))
  t:add(f_tick, buf(10, 2))
  local off = 12
  pinfo.cols.info = string.format("%s seq=%d ack=%d tick=%d", types[ptype] or "?",
                                  buf(2, 2):uint(), buf(4, 2):uint(), buf(10, 2):uint())
  if ptype == 0 and buf:len() > 12 then
    local n = buf(12, 1):uint()
    t:add(f_name, buf(13, n))
  elseif ptype == 1 and buf:len() >= 19 then
    t:add(f_pid, buf(12, 1))
    t:add(buf(13, 1), "Tick rate: " .. buf(13, 1):uint() .. " Hz")
    t:add(buf(14, 1), "Snapshot every: " .. buf(14, 1):uint() .. " ticks")
    t:add(buf(15, 4), string.format("Arena: %d x %d", buf(15, 2):uint(), buf(17, 2):uint()))
  elseif ptype == 2 then
    local k = buf(12, 1):uint()
    t:add(f_k, buf(12, 1)); t:add(f_first, buf(13, 2))
    for i = 0, k - 1 do t:add(f_buttons, buf(15 + i, 1)) end
    off = 15 + k
    pinfo.cols.info:append(string.format("  K=%d", k))
    reliable_block(buf, off, t)
  elseif ptype == 3 then
    t:add(f_lp, buf(12, 2)); t:add(f_base, buf(14, 2))
    local np = buf(16, 1):uint(); t:add(f_nplayers, buf(16, 1)); off = 17
    for i = 1, np do
      local mask = buf(off + 1, 1):uint()
      local len = 2
      if bit.band(mask, 1) ~= 0 then len = len + 2 end
      if bit.band(mask, 2) ~= 0 then len = len + 2 end
      if bit.band(mask, 4) ~= 0 then len = len + 2 end
      if bit.band(mask, 8) ~= 0 then len = len + 1 end
      t:add(buf(off, len), string.format("player %d, mask 0x%x", buf(off, 1):uint(), mask))
      off = off + len
    end
    local nr = buf(off, 1):uint(); t:add(f_nremoved, buf(off, 1)); off = off + 1 + nr
    local no = buf(off, 1):uint(); t:add(f_norbs, buf(off, 1)); off = off + 1
    for i = 1, no do
      t:add(buf(off, 5), string.format("orb %d at (%d,%d)", buf(off, 1):uint(),
                                       buf(off + 1, 2):uint(), buf(off + 3, 2):uint()))
      off = off + 5
    end
    pinfo.cols.info:append(buf(14, 2):uint() == 0xFFFF and "  FULL" or "  delta")
    reliable_block(buf, off, t)
  elseif ptype == 4 or ptype == 6 then
    reliable_block(buf, 12, t)
  end
  return buf:len()
end

DissectorTable.get("udp.port"):add(5000, sprint)
sprint:register_heuristic("udp", function(buf, pinfo, tree)
  if buf:len() >= 12 and buf(0, 1):uint() == 0x53 and bit.rshift(buf(1, 1):uint(), 4) == 1
     and bit.band(buf(1, 1):uint(), 0x0F) <= 6 then
    sprint.dissector(buf, pinfo, tree); return true
  end
  return false
end)
