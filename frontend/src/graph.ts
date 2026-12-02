/** Pure graph helpers used by the UI and native Node regression tests. */
export interface GraphNode { id: string; kind: string; depends_on: string[]; input_schema?: {type:string}|null; output_schema?: {type:string}|null }
export function canConnect(nodes: readonly GraphNode[], source: string, target: string): boolean {
  const byId = new Map(nodes.map(node => [node.id, node]));
  const a = byId.get(source), b = byId.get(target);
  if (!a || !b || a === b || a.kind === 'output' || b.kind === 'input') return false;
  const actual=a.output_schema?.type, expected=b.input_schema?.type;
  if(actual&&expected&&actual!==expected&&!(actual==='integer'&&expected==='number'))return false;
  const seen = new Set<string>();
  const pending = [source];
  while (pending.length) {
    const id = pending.pop()!;
    if (id === target) return false;
    if (seen.has(id)) continue;
    seen.add(id);
    pending.push(...(byId.get(id)?.depends_on ?? []));
  }
  return true;
}

/** Index incident edges once per graph edit, not on every pointer move. */
export function edgeAdjacency(nodes: readonly GraphNode[]): Map<string, [string,string][]> {
  const result = new Map<string,[string,string][]>();
  for (const node of nodes) result.set(node.id, []);
  for (const target of nodes) for (const source of target.depends_on) {
    if (!result.has(source) || source === target.id) continue;
    const pair: [string,string] = [source,target.id];
    result.get(source)!.push(pair); result.get(target.id)!.push(pair);
  }
  return result;
}
