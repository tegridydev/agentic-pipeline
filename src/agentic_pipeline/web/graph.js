export function canConnect(nodes, source, target) {
    const byId = new Map(nodes.map(node => [node.id, node]));
    const a = byId.get(source), b = byId.get(target);
    if (!a || !b || a === b || a.kind === 'output' || b.kind === 'input')
        return false;
    const actual = a.output_schema?.type, expected = b.input_schema?.type;
    if (actual && expected && actual !== expected && !(actual === 'integer' && expected === 'number'))
        return false;
    const seen = new Set();
    const pending = [source];
    while (pending.length) {
        const id = pending.pop();
        if (id === target)
            return false;
        if (seen.has(id))
            continue;
        seen.add(id);
        pending.push(...(byId.get(id)?.depends_on ?? []));
    }
    return true;
}
/** Index incident edges once per graph edit, not on every pointer move. */
export function edgeAdjacency(nodes) {
    const result = new Map();
    for (const node of nodes)
        result.set(node.id, []);
    for (const target of nodes)
        for (const source of target.depends_on) {
            if (!result.has(source) || source === target.id)
                continue;
            const pair = [source, target.id];
            result.get(source).push(pair);
            result.get(target.id).push(pair);
        }
    return result;
}
