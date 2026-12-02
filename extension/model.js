/* Toolkit-free view models, shared by Shell and the Node acceptance tests. */
export const ACTIVE = new Set(['LIVE', 'HALFTIME', 'EXTRA_TIME', 'PENALTIES']);
export const SIZES = {comfortable: [304, 208]};
const clamp = (value, low, high) => Math.max(low, Math.min(high, value));
export function monitorFor(id, monitors) {
    return monitors.find(m => m.id === id) ?? monitors.find(m => m.primary) ?? monitors[0];
}
export function rectFor(widget, monitor) {
    const [wantedWidth, wantedHeight] = SIZES[widget.size] ?? SIZES.comfortable;
    const ix = Math.min(24, monitor.width / 4), iy = Math.min(24, monitor.height / 4);
    const width = Math.min(wantedWidth, monitor.width - 2*ix);
    const height = Math.min(wantedHeight, monitor.height - 2*iy);
    return {x: monitor.x + ix + Math.round(clamp(widget.x, 0, 1) * Math.max(0, monitor.width - 2*ix - width)),
        y: monitor.y + iy + Math.round(clamp(widget.y, 0, 1) * Math.max(0, monitor.height - 2*iy - height)), width, height};
}
export function snap(x, y, width, height, work, neighbours = []) {
    const maxX = Math.max(0, work.width - width);
    const maxY = Math.max(0, work.height - height);
    x = clamp(x - work.x, 0, maxX);
    y = clamp(y - work.y, 0, maxY);
    const xs = [0, maxX], ys = [0, maxY];
    for (const rect of neighbours) {
        xs.push(rect.x - work.x, rect.x - work.x + rect.width + 12, rect.x - work.x - width - 12);
        ys.push(rect.y - work.y, rect.y - work.y + rect.height + 12, rect.y - work.y - height - 12);
    }
    const guides = [];
    for (const [axis, values, current] of [['x', xs, x], ['y', ys, y]]) {
        const target = values.reduce((a, b) => Math.abs(a - current) <= Math.abs(b - current) ? a : b);
        if (Math.abs(target - current) <= 12) {
            if (axis === 'x') x = clamp(target, 0, maxX);
            else y = clamp(target, 0, maxY);
            guides.push(axis);
        }
    }
    return {x: work.x + x, y: work.y + y, relativeX: maxX ? x / maxX : 0,
        relativeY: maxY ? y / maxY : 0, guides};
}
export function popupPosition(work, width, height, corner) {
    width = Math.min(width, work.width);
    height = Math.min(height, work.height);
    const ix = Math.min(24, (work.width - width) / 2), iy = Math.min(24, (work.height - height) / 2);
    return [work.x + (corner.endsWith('left') ? ix : work.width - width - ix),
        work.y + (corner.startsWith('top') ? iy : work.height - height - iy)];
}
export function fixtureFor(state, team) {
    const matches = state.matches.filter(m => m.home === team || m.away === team);
    const playing = matches.filter(m => ACTIVE.has(m.status));
    const upcoming = matches.filter(m => m.status === 'UPCOMING');
    const candidates = playing.length ? playing : upcoming.length ? upcoming : matches;
    return candidates.sort((a, b) => (playing.length || upcoming.length ? 1 : -1) * (a.kickoff ?? '').localeCompare(b.kickoff ?? ''))[0];
}
export function score(match) { return `${match.home_score ?? '—'}–${match.away_score ?? '—'}`; }
export function phase(match) { return `${match.status.replaceAll('_', ' ')}${match.minute != null ? ` · ${match.minute}′` : ''}`; }
export function freshness(state) {
    if (state.settings?.spoiler) return 'Scores hidden · spoiler mode';
    if (!state.tracking_enabled) return 'Tracking stopped';
    if (state.demo !== false) return 'DEMO · fictional match data';
    const info = state.freshness ?? {};
    const fetched = info.updated_at ? new Date(info.updated_at * 1000).toLocaleTimeString([], {hour: '2-digit', minute: '2-digit'}) : 'never';
    const status = ['offline', 'unavailable', 'error'].includes(info.status) ? `${info.status.toUpperCase()} · ` : '';
    return `${status}${info.stale ? 'STALE · ' : ''}Fetched ${fetched}`;
}

export function available(widget, widgets, monitors) {
    const work = monitorFor(widget.monitor, monitors);
    if (!work) return false;
    const a = rectFor(widget, work);
    return widgets.every(other => {
        if (other.id === widget.id || monitorFor(other.monitor, monitors)?.id !== work.id) return true;
        const b = rectFor(other, work);
        return !(a.x < b.x+b.width+8 && b.x < a.x+a.width+8 && a.y < b.y+b.height+8 && b.y < a.y+a.height+8);
    });
}
export function foreground(color) {
    const channels = [1,3,5].map(i => parseInt(color.slice(i,i+2),16)/255).map(c => c <= .04045 ? c/12.92 : ((c+.055)/1.055)**2.4);
    return channels[0]*.2126+channels[1]*.7152+channels[2]*.0722 > .179 ? '#101010' : '#ffffff';
}

export function ordinal(value) {
    if (!Number.isInteger(value)) return '—';
    const mod = value % 100;
    return `${value}${mod>=10 && mod<=20 ? 'th' : ({1:'st',2:'nd',3:'rd'}[value%10] ?? 'th')}`;
}
export function standingLines(state, teamId) {
    const team = state.teams[teamId];
    const result = [`${ordinal(team.position)} · ${state.leagues[team.league] ?? 'League'}`];
    const seen = new Set([team.league]);
    for (const [key, group] of Object.entries(state.table_groups ?? {})) {
        if (!['2001','2146'].includes(group.league?.split(':').at(-1)) || group.type !== 'TOTAL' || seen.has(group.league)) continue;
        const row = (state.tables[key] ?? []).find(r => r.id === teamId);
        if (Number.isInteger(row?.position)) { result.push(`${ordinal(row.position)} · ${state.leagues[group.league] ?? 'Competition'}`); seen.add(group.league); }
    }
    return result;
}
export function cardFixture(state, teamId, match) {
    if (!match) return 'No upcoming match';
    const opponent = state.teams[match.home === teamId ? match.away : match.home];
    if (state.settings?.spoiler) return `${opponent.short} · Score hidden`;
    if (match.status === 'UPCOMING') {
        const when = new Date(match.kickoff);
        return `${opponent.short} · ${when.toLocaleDateString('en-US',{month:'short',day:'numeric'})}, ${when.toLocaleTimeString('en-US',{hour:'2-digit',minute:'2-digit',hour12:true})}`;
    }
    return `${opponent.short} · ${score(match)}${match.minute != null ? ` · ${match.minute}′` : ''}`;
}
