import assert from 'node:assert/strict';
import fs from 'node:fs';
const source = fs.readFileSync(new URL('../extension/model.js', import.meta.url), 'utf8');
const {rectFor, snap, popupPosition, monitorFor, freshness} = await import(`data:text/javascript;base64,${Buffer.from(source).toString('base64')}`);
const work = {id:'screen', x:-1200, y:32, width:1200, height:768, primary:true};
for (const size of ['comfortable']) {
    for (const x of [0,.5,1]) {
        const rect = rectFor({size,x,y:1},work);
        assert(rect.x >= work.x && rect.x + rect.width <= 0);
        assert(rect.y + rect.height <= work.y + work.height);
    }
}
assert.equal(monitorFor('removed',[work]),work);
const fetched = freshness({demo:false, tracking_enabled:true, freshness:{status:'delayed', updated_at:1796160000}});
assert.match(fetched, /^Fetched /);
assert.doesNotMatch(fetched, /delay/i);
assert.equal(snap(work.x+5,work.y+6,260,112,work).relativeX,0);
for (const corner of ['top-left','top-right','bottom-left','bottom-right']) {
    const [x,y] = popupPosition(work,350,104,corner);
    assert(x>=work.x && x+350<=0 && y>=work.y && y+104<=800);
}
console.log('Shell model checks passed: monitor fallback, bounds, presets, snapping, four popup corners');
