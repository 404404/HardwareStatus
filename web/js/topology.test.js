const test = require('node:test');
const assert = require('node:assert/strict');
const topology = require('./topology.js');

test('collector priority selects a healthy source without hiding an observed outage', () => {
  const node = {type:'gateway',collector:'unifi',target_id:'gateway-a',
    bindings:[{device_id:'source-a'},{device_id:'source-b'}]};
  const make = id => ({device_id:id,client_type:'virtual',status:'online',
    collection_context:{collectors:{unifi:{target_id:'gateway-a'}}},
    unifi:{configured:true,api:{telemetry:{identity:{status:'online'}}}}});
  const primary=make('source-a'), secondary=make('source-b');
  assert.equal(topology.sourceFor(node,[primary,secondary]).device.device_id,'source-a');
  primary.unifi.error={code:'transport_error'};
  assert.equal(topology.sourceFor(node,[primary,secondary]).device.device_id,'source-b');
  delete primary.unifi.error;
  primary.unifi.api.telemetry.identity.status='offline';
  const outage=topology.sourceFor(node,[primary,secondary]);
  assert.equal(outage.device.device_id,'source-a');
  assert.equal(outage.state,'offline');
  primary.stale=true;
  assert.equal(topology.sourceFor(node,[primary,secondary]).device.device_id,'source-b');
  secondary.collection_context.collectors.unifi.target_id='gateway-b';
  assert.equal(topology.sourceFor(node,[primary,secondary]).state,'stale');
});

test('rates distinguish unknown and zero and use decimal bits', () => {
  assert.equal(topology.rate(null), '—');
  assert.equal(topology.rate(0), '0 bps');
  assert.equal(topology.rate(125000), '1.0 Mbps');
  assert.equal(topology.rate(125000000), '1.0 Gbps');
});

test('ordered sources prefer fresh matching targets and preserve stale', () => {
  const node = {type:'gateway',collector:'unifi',target_id:'gw',bindings:[{device_id:'a'},{device_id:'b'}]};
  const servers = [
    {device_id:'a',client_type:'virtual',status:'stale',collection_context:{collectors:{unifi:{target_id:'gw'}}},unifi:{configured:true}},
    {device_id:'b',client_type:'virtual',status:'online',collection_context:{collectors:{unifi:{target_id:'gw'}}},unifi:{configured:true,api:{telemetry:{identity:{status:'online'}}}}}
  ];
  assert.equal(topology.sourceFor(node,servers).device.device_id,'b');
  servers[1].collection_context.collectors.unifi.target_id = 'other';
  assert.equal(topology.sourceFor(node,servers).state,'stale');
  servers[0].collection_context.collectors.unifi.target_id = 'other';
  assert.equal(topology.sourceFor(node,servers).state,'unknown');
});

test('layout retains independent nodes, handles hidden parents and large branches', () => {
  const nodes = [{id:'i',type:'internet'}, {id:'s',type:'site',parent:'i'},
    {id:'g',type:'gateway',parent:'s'}, {id:'hidden',type:'device',parent:'g',visible:false}];
  for(let i=0;i<25;i++) nodes.push({id:'service-'+i,type:'service',parent:'hidden'});
  nodes.push({id:'orphan',type:'device'});
  const layout = topology.layoutNodes({nodes});
  assert.equal(layout.length,29);
  assert.equal(layout.find(x=>x.node.id==='service-0').parent,'g');
  assert.equal(layout.find(x=>x.node.id==='orphan').parent,'');
  assert.equal(layout.find(x=>x.node.id==='s').cardEnd,2);
});

test('untrusted names are escaped and unbound Keystone is unknown', () => {
  const item = {node:{id:'s',type:'service',display_name:'<script>',collector:'keystone'},column:4,start:1,cardEnd:2,depth:0};
  const html = topology.cardMarkup(item,[],'en',{});
  assert.match(html,/&lt;script&gt;/);
  assert.match(html,/No verified Keystone source/);
  assert.doesNotMatch(html,/<script>/);
});

test('Keystone uses only matching exports and suppresses stale counts', () => {
  const item = {node:{id:'s',type:'service',display_name:'Keystone',collector:'keystone',target_id:'a'},column:4,start:1,cardEnd:2,depth:0};
  const snapshot = {status:'available',targets:[{target_id:'a',state:'running',cameras:{online:2,total:3}}]};
  assert.match(topology.cardMarkup(item,[],'en',{},snapshot),/2 \/ 3 cameras online/);
  snapshot.targets[0].stale = true;
  assert.doesNotMatch(topology.cardMarkup(item,[],'en',{},snapshot),/2 \/ 3/);
  snapshot.targets[0].target_id = 'other';
  assert.match(topology.cardMarkup(item,[],'en',{},snapshot),/No verified Keystone source/);
  snapshot.status = 'collection_failed';
  assert.match(topology.cardMarkup(item,[],'en',{},snapshot),/Collection failed/);
});

test('unassigned physical devices remain visible without a site assignment', () => {
  const graph = {version:1,nodes:[{id:'internet',type:'internet'},
    {id:'host',type:'device',visible:false,bindings:[{device_id:'a'}]}]};
  const servers = [{device_id:'a',client_type:'physical'}, {device_id:'b',client_type:'physical',display_name:'B'},
    {device_id:'c',client_type:'virtual'}];
  const expanded = topology.withUnassigned(graph,servers,'en');
  assert.equal(graph.nodes.length,2);
  assert.equal(expanded.nodes.length,4);
  assert.equal(expanded.nodes[2].display_name,'Unassigned');
  assert.equal(expanded.nodes[3].bindings[0].device_id,'b');
  assert.equal(expanded.nodes[2].parent,undefined);
  assert.equal(topology.withUnassigned(graph,[servers[0],servers[2]],'en'),graph);
});

test('Hermes distinguishes disabled, unreported and failed collection', () => {
  const node = {type:'service',collector:'hermes',bindings:[{device_id:'a'}]};
  const device = {device_id:'a',status:'online',hermes:{profiles:[{service_status:'disabled'}]}};
  assert.equal(topology.sourceFor(node,[device]).state,'disabled');
  device.hermes = {error:{code:'not_reported'}};
  assert.equal(topology.sourceFor(node,[device]).state,'unknown');
  device.hermes = {error:{code:'timeout'}};
  assert.equal(topology.sourceFor(node,[device]).state,'failed');
});
