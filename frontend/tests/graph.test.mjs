import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
const source=readFileSync(new URL('../../src/agentic_pipeline/web/graph.js',import.meta.url),'utf8');
const {canConnect}=await import('data:text/javascript;base64,'+Buffer.from(source).toString('base64'));
const nodes=[{id:'a',kind:'input',depends_on:[]},{id:'b',kind:'identity',depends_on:['a']},{id:'c',kind:'identity',depends_on:['b']},{id:'d',kind:'output',depends_on:['c']}];
test('legal links',()=>assert.equal(canConnect(nodes,'a','c'),true));
test('reject cycles',()=>assert.equal(canConnect(nodes,'c','b'),false));
test('reject invalid node direction',()=>{assert.equal(canConnect(nodes,'d','b'),false);assert.equal(canConnect(nodes,'b','a'),false);assert.equal(canConnect(nodes,'b','b'),false);assert.equal(canConnect(nodes,'missing','b'),false)});

test('reject incompatible declared port types',()=>{const typed=[{...nodes[0],output_schema:{type:'string'}},{...nodes[1],input_schema:{type:'object'}}];assert.equal(canConnect(typed,'a','b'),false)});
test('integer output can feed number input',()=>{const typed=[{...nodes[0],output_schema:{type:'integer'}},{...nodes[1],input_schema:{type:'number'}}];assert.equal(canConnect(typed,'a','b'),true)});
const {edgeAdjacency}=await import('data:text/javascript;base64,'+Buffer.from(source).toString('base64'));
test('adjacency updates only incident edges',()=>{const a=edgeAdjacency(nodes);assert.deepEqual(a.get('b'),[['a','b'],['b','c']]);assert.deepEqual(a.get('d'),[['c','d']]);});
test('adjacency ignores unknown and self edges',()=>{const a=edgeAdjacency([{id:'a',kind:'input',depends_on:['a','missing']}]);assert.deepEqual(a.get('a'),[]);});
