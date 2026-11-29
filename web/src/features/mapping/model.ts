// Pure operations on a field mapping. Every function returns a new Mapping and never mutates its input,
// so the editor can keep an undo stack of snapshots.
import type { FieldPanel, FieldProfile, GroupRole, Mapping, MappingGroup } from "@/lib/types";

export interface FieldRef { sid: string; field: string }
export type FieldMeta = Record<string, FieldProfile>; // key: `${sid}|${field}`

const clone = (m: Mapping): Mapping => structuredClone(m);
const prune = (m: Mapping): Mapping => ({ ...m, groups: m.groups.filter((g) => Object.keys(g.members).length > 0) });
const indexOf = (m: Mapping, r: FieldRef) => m.groups.findIndex((g) => g.members[r.sid] === r.field);

function inferRole(members: Record<string, string>, meta: FieldMeta): GroupRole {
  const types = Object.entries(members).map(([s, f]) => meta[`${s}|${f}`]?.dtype);
  if (types.length && types.every((t) => t === "decimal")) return "reconcile";
  if (types.length && types.every((t) => t === "identifier")) return "key";
  return "compare";
}

function newGroup(m: Mapping, members: Record<string, string>, meta: FieldMeta): MappingGroup {
  const ids = new Set(m.groups.map((g) => g.id));
  let n = m.groups.length + 1;
  while (ids.has(`g${n}`)) n++;
  return {
    id: `g${n}`, name: Object.values(members)[0], status: "common", role: inferRole(members, meta), members,
    confidence: 1, evidence: ["linked manually"], origin: "manual", mapping_file: null,
  };
}

/** Link field a with field b (different sources): b's group absorbs a, or a's group absorbs b, or a new group forms. */
export function link(m0: Mapping, a: FieldRef, b: FieldRef, meta: FieldMeta): Mapping {
  if (a.sid === b.sid) return m0;
  const m = clone(m0);
  const ga = indexOf(m, a), gb = indexOf(m, b);
  if (ga >= 0 && ga === gb) return m0;
  if (gb >= 0) {
    if (ga >= 0) delete m.groups[ga].members[a.sid];
    m.groups[gb].members[a.sid] = a.field;
    m.groups[gb].origin = "manual";
  } else if (ga >= 0) {
    m.groups[ga].members[b.sid] = b.field;
    m.groups[ga].origin = "manual";
  } else {
    m.groups.push(newGroup(m, { [a.sid]: a.field, [b.sid]: b.field }, meta));
  }
  return prune(m);
}

/** Fields of one source in display order: group slots first (null where the group lacks this source), then unmapped. */
export function slotsFor(m: Mapping, panel: FieldPanel): (string | null)[] {
  const slots = m.groups.map((g) => g.members[panel.source_id] ?? null);
  const used = new Set(slots.filter(Boolean));
  return [...slots, ...panel.fields.map((f) => f.name).filter((n) => !used.has(n))];
}

/** Swap the fields in two slots of one source; moving a field onto a group's row puts it in that group. */
export function swapSlots(m0: Mapping, panel: FieldPanel, i: number, j: number): Mapping {
  const slots = slotsFor(m0, panel);
  if (i === j || i < 0 || j < 0 || i >= slots.length || j >= slots.length) return m0;
  const m = clone(m0);
  const G = m.groups.length, sid = panel.source_id;
  const put = (slot: number, f: string | null) => {
    if (slot >= G) return;
    if (f) m.groups[slot].members[sid] = f; else delete m.groups[slot].members[sid];
    m.groups[slot].origin = "manual";
  };
  put(j, slots[i]);
  put(i, slots[j]);
  return prune(m);
}

export function unlink(m: Mapping, groupId: string): Mapping {
  return { ...m, groups: m.groups.filter((g) => g.id !== groupId) };
}

export function setGroup(m: Mapping, groupId: string, patch: Partial<MappingGroup>): Mapping {
  return { ...m, groups: m.groups.map((g) => (g.id === groupId ? { ...g, ...patch, origin: "manual" } : g)) };
}

export function moveGroup(m: Mapping, from: number, to: number): Mapping {
  const groups = [...m.groups];
  const [g] = groups.splice(from, 1);
  groups.splice(to, 0, g);
  return { ...m, groups };
}

export function clearAll(m: Mapping): Mapping {
  return { ...m, groups: [] };
}

/** Link unmapped fields that sit at the same position in every source. */
export function pairByPosition(m0: Mapping, panels: FieldPanel[], meta: FieldMeta): Mapping {
  const m = clone(m0);
  const G = m.groups.length;
  const extra = panels.map((p) => slotsFor(m0, p).slice(G).filter((f): f is string => !!f));
  const n = Math.max(0, ...extra.map((l) => l.length));
  for (let i = 0; i < n; i++) {
    const members: Record<string, string> = {};
    panels.forEach((p, k) => { if (extra[k][i]) members[p.source_id] = extra[k][i]; });
    if (Object.keys(members).length >= 2) m.groups.push(newGroup(m, members, meta));
  }
  return m;
}

export function buildMeta(panels: FieldPanel[]): FieldMeta {
  return Object.fromEntries(panels.flatMap((p) => p.fields.map((f) => [`${p.source_id}|${f.name}`, f])));
}

/** Colour class of a group: reconcile fields are always gold; otherwise by match status. */
export const groupClass = (g: MappingGroup) => (g.role === "reconcile" ? "reconcile" : g.status);
