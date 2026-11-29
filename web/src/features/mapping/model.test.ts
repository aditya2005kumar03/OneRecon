import { describe, expect, it } from "vitest";
import type { FieldPanel, Mapping } from "@/lib/types";
import { clearAll, link, moveGroup, pairByPosition, setGroup, slotsFor, swapSlots, unlink } from "./model";

const panels: FieldPanel[] = [
  { source_id: "1", source: "GL", status: "ready", records: 3, fields: [
    { name: "TransactionID", dtype: "identifier" }, { name: "Amount", dtype: "decimal" }, { name: "Currency", dtype: "category" }, { name: "Memo", dtype: "text" }] },
  { source_id: "2", source: "MA", status: "ready", records: 3, fields: [
    { name: "TxnId", dtype: "identifier" }, { name: "Amt", dtype: "decimal" }, { name: "Ccy", dtype: "category" }] },
];
const meta = Object.fromEntries(panels.flatMap((p) => p.fields.map((f) => [`${p.source_id}|${f.name}`, f])));
const base = (): Mapping => ({ groups: [
  { id: "g1", name: "TransactionID", status: "common", role: "key", members: { "1": "TransactionID", "2": "TxnId" } },
] });

describe("mapping model", () => {
  it("links two unmapped fields into a new group with a role inferred from their types", () => {
    const m = link(base(), { sid: "1", field: "Amount" }, { sid: "2", field: "Amt" }, meta);
    expect(m.groups).toHaveLength(2);
    expect(m.groups[1]).toMatchObject({ id: "g2", name: "Amount", role: "reconcile", status: "common", origin: "manual", members: { "1": "Amount", "2": "Amt" } });
    const c = link(base(), { sid: "1", field: "Currency" }, { sid: "2", field: "Ccy" }, meta);
    expect(c.groups[1].role).toBe("compare");
  });

  it("moves a member into an existing group and drops groups left with no members", () => {
    let m = link(base(), { sid: "1", field: "Amount" }, { sid: "2", field: "Amt" }, meta);
    m = link(m, { sid: "2", field: "Amt" }, { sid: "1", field: "TransactionID" }, meta);
    expect(m.groups.find((g) => g.id === "g1")!.members).toEqual({ "1": "TransactionID", "2": "Amt" });
    expect(m.groups.find((g) => g.id === "g2")!.members).toEqual({ "1": "Amount" });
  });

  it("ignores links inside one source and links that already exist", () => {
    expect(link(base(), { sid: "1", field: "Amount" }, { sid: "1", field: "Memo" }, meta)).toEqual(base());
    expect(link(base(), { sid: "1", field: "TransactionID" }, { sid: "2", field: "TxnId" }, meta)).toEqual(base());
  });

  it("does not mutate its input", () => {
    const m0 = base();
    link(m0, { sid: "1", field: "Amount" }, { sid: "2", field: "Amt" }, meta);
    expect(m0).toEqual(base());
  });

  it("lists slots: grouped fields in group order, then unmapped fields", () => {
    expect(slotsFor(base(), panels[0])).toEqual(["TransactionID", "Amount", "Currency", "Memo"]);
    const m = link(base(), { sid: "1", field: "Currency" }, { sid: "2", field: "Ccy" }, meta);
    expect(slotsFor(m, panels[1])).toEqual(["TxnId", "Ccy", "Amt"]);
  });

  it("swaps slots so rows line up, re-forming groups", () => {
    const m = link(base(), { sid: "1", field: "Amount" }, { sid: "2", field: "Amt" }, meta);
    const s = swapSlots(m, panels[1], 0, 1); // MA: Amt into group g1, TxnId into g2
    expect(s.groups[0].members["2"]).toBe("Amt");
    expect(s.groups[1].members["2"]).toBe("TxnId");
  });

  it("pairs unmapped fields by position", () => {
    const m = pairByPosition(base(), panels, meta);
    expect(m.groups.map((g) => g.members)).toEqual([
      { "1": "TransactionID", "2": "TxnId" }, { "1": "Amount", "2": "Amt" }, { "1": "Currency", "2": "Ccy" },
    ]);
  });

  it("unlinks, edits, reorders and clears groups", () => {
    const m = link(base(), { sid: "1", field: "Amount" }, { sid: "2", field: "Amt" }, meta);
    expect(unlink(m, "g1").groups.map((g) => g.id)).toEqual(["g2"]);
    expect(setGroup(m, "g2", { status: "potential" }).groups[1]).toMatchObject({ status: "potential", origin: "manual" });
    expect(moveGroup(m, 1, 0).groups.map((g) => g.id)).toEqual(["g2", "g1"]);
    expect(clearAll(m).groups).toEqual([]);
  });
});
