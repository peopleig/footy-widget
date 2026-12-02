import Clutter from 'gi://Clutter';
import St from 'gi://St';
import Gio from 'gi://Gio';
import Meta from 'gi://Meta';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import * as PopupMenu from 'resource:///org/gnome/shell/ui/popupMenu.js';
import {available, foreground, fixtureFor, standingLines, cardFixture, freshness, monitorFor, phase, rectFor, score, snap} from './model.js';

export class Cards {
    constructor(extension) {
        this.extension = extension;
        this.items = new Map();
        this.retiring = new Set();
        this.drag = null;
        this.inputIslands = [];
        this.windowSignals = new Map();
        this.layer = new St.Widget({name: 'footy-desktop-layer', layout_manager: new Clutter.FixedLayout(), reactive: false});
        global.window_group.add_child(this.layer);
        this.guides = ['x', 'y'].map(() => new St.Widget({style_class: 'footy-snap-guide', reactive: false, visible: false}));
        for (const guide of this.guides) this.layer.add_child(guide);
    }
    accept(state) {
        if (this.drag && (!state.edit_mode || state.widgets.some(item => item.id === this.drag.id &&
            ['x','y','monitor','size'].some(key => item[key] !== this.drag.original[key])))) this.cancel();
        const active = new Set(state.widgets.map(item => item.id));
        for (const [id, card] of this.items) {
            if (active.has(id)) continue;
            this.items.delete(id);
            if (Meta.is_wayland_compositor()) Main.layoutManager.untrackChrome(card.actor);
            if (this.drag?.id === id) this.cancel();
            card.actor.reactive = false;
            if (this.extension.motion()) {
                this.retiring.add(card.actor);
                card.actor.ease({opacity: 0, duration: 140, onComplete: () => {card.actor.destroy(); this.retiring.delete(card.actor);}});
            } else card.actor.destroy();
        }
        for (const item of state.widgets) {
            let card = this.items.get(item.id);
            if (!card) { card = this.create(item); this.items.set(item.id, card); }
            card.item = {...item};

            const team = state.teams[item.team];
            const match = fixtureFor(state, item.team);
            card.title.text = `${state.edit_mode ? `#${item.number} · ` : ''}${team.name.toUpperCase()}`;
            card.crest.gicon = team.badge_path ? Gio.icon_new_for_string(team.badge_path) : null;
            card.crest.visible = !!team.badge_path;
            card.crest.icon_size = 52;
            const hidden = state.settings?.spoiler;
            card.fixture.text = cardFixture(state, item.team, match);
            card.rank.text = hidden ? 'Scores hidden' : standingLines(state,item.team).join('\n');
            card.form.text = hidden ? '' : `Form · ${team.form && team.form !== 'unavailable' ? team.form : '—'}`;
            card.note.visible = false;
            card.status.visible = false;
            card.rank.visible = true;
            card.form.visible = !hidden && true;
            card.body.accessible_name = `${team.name}. ${card.fixture.text}. ${card.rank.text}. ${card.form.text}`;
            card.match = match;
            card.venue.visible = !!match;
            if (match) {
                const home = match.home === item.team;
                card.venue.gicon = Gio.icon_new_for_string(`${this.extension.path}/assets/${home ? 'home_stadium' : 'away'}-symbolic.svg`);
                card.venue.accessible_name = home ? 'Home match' : 'Away match';
            }
            card.grip.visible = state.edit_mode;
            const bg = /^#[0-9a-fA-F]{6}$/.test(item.color) ? item.color : '#000000';
            const border = /^#[0-9a-fA-F]{6}$/.test(item.border_color) ? item.border_color : '#ffffff';
            const ink = /^#[0-9a-fA-F]{6}$/.test(item.text_color ?? '') ? item.text_color : item.background_image ? '#ffffff' : foreground(bg);
            let background = '';
            if (item.background_image) {
                const mode = item.image_fit === 'auto' ? (item.image_width < 304 || item.image_height < 208 ? 'stretch' : 'cover') : item.image_fit;
                background = `background-image: url("${Gio.File.new_for_path(item.background_image).get_uri()}"); background-size: ${mode === 'stretch' ? '100% 100%' : 'cover'}; background-position: center;`;
            }
            card.actor.set_style(`font-family: "PT Sans"; background-color: ${bg}; ${background} color: ${ink}; border-radius: 18px; border: 1px ${state.edit_mode ? 'dashed' : 'solid'} ${border}; padding: 24px 16px 16px;`);
            card.title.set_style(`color: ${ink}; font-size: 24px; font-weight: bold;`);
            card.fixture.set_style(`color: ${ink}; font-size: 17px; font-weight: bold;`);
            for (const name of ['rank','form']) card[name].set_style(`color: ${ink}; font-size: 12px; font-weight: bold;`);
            card.venue.set_style(`color: ${ink};`);
            card.venue.icon_size = 22;

            card.title.y_align = Clutter.ActorAlign.CENTER;
            // St reapplies CSS margins on hover/theme changes. Keep layout in
            // the style node rather than setting Actor margin properties.
            card.header.set_style(`height: 52px; margin-bottom: ${state.edit_mode ? 8 : 20}px;`);
            card.fixtureRow.set_style('margin-bottom: 10px;');
            card.form.set_style(`color: ${ink}; font-size: 12px; font-weight: bold; margin-top: ${state.edit_mode ? 6 : 10}px;`);
            card.actor[state.edit_mode ? 'add_style_class_name' : 'remove_style_class_name']('footy-card-edit');
            if (this.drag?.id !== item.id) this.position(card);
        }
        this.restack();
        this.visibility();
    }
    create(item) {
        const actor = new St.BoxLayout({name: `footy-card-${item.id}`, style_class: 'footy-desktop-card', vertical: true,
            reactive: true, clip_to_allocation: true});
        const grip = new St.Button({style_class: 'footy-card-grip', label: '⠿  Position', can_focus: true, accessible_name: 'Choose a grid position'});
        actor.add_child(grip);
        const body = new St.Button({style_class: 'footy-card-body', can_focus: true, x_expand: true, y_expand: true});
        const content = new St.BoxLayout({vertical: true, style_class: 'footy-desktop-content', y_align: Clutter.ActorAlign.START});
        const card = {actor, body, grip, item: {...item}, phase: null};
        for (const [name, css] of [['title', 'title'], ['fixture', 'score'], ['status', 'note'], ['rank', 'note'], ['form', 'note'], ['note', 'note']]) {
            card[name] = new St.Label({style_class: `footy-desktop-${css}`, x_expand: true});
            content.add_child(card[name]);
        }
        const header = new St.BoxLayout({style_class: 'footy-card-header'}); card.header = header;
        content.remove_child(card.title);
        card.crest = new St.Icon({icon_size: 28, visible: false});
        card.venue = new St.Icon({icon_size: 22, visible: false});
        header.add_child(card.crest);
        header.add_child(card.title);
        content.remove_child(card.fixture);
        const fixtureRow = new St.BoxLayout({style_class: 'footy-card-fixture-row'}); card.fixtureRow = fixtureRow;
        fixtureRow.add_child(card.venue); fixtureRow.add_child(card.fixture);
        content.insert_child_at_index(header, 0);
        content.insert_child_at_index(fixtureRow, 1);
        body.set_child(content);
        actor.add_child(body);
        body.connect('clicked', () => { if (card.match && !this.extension.state.edit_mode) this.extension.command('open', {fixture_id: card.match.id}); });
        actor.connect('button-press-event', (unused, event) => {
            if (event.get_button() === 3) { this.contextMenu(card); return Clutter.EVENT_STOP; }
            return Clutter.EVENT_PROPAGATE;
        });
        grip.connect('clicked', () => {
            if (this.extension.state?.edit_mode) this.positionMenu(card);
        });
        this.layer.add_child(actor);
        if (Meta.is_wayland_compositor()) Main.layoutManager.trackChrome(actor, {affectsInputRegion: true, affectsStruts: false, trackFullscreen: false});
        return card;
    }
    position(card) {
        const monitor = monitorFor(card.item.monitor, this.extension.monitors);
        if (!monitor) { card.actor.hide(); return; }
        const rect = rectFor(card.item, monitor);
        const previousX = card.actor.x + card.actor.translation_x;
        const previousY = card.actor.y + card.actor.translation_y;
        card.actor.set_position(rect.x, rect.y);
        if (this.snappingId === card.item.id) {
            this.snappingId = null;
            if (this.extension.motion()) {
                card.actor.translation_x = previousX - rect.x;
                card.actor.translation_y = previousY - rect.y;
                card.actor.ease({translation_x: 0, translation_y: 0, duration: 140});
            }
        }
        card.actor.set_size(rect.width, rect.height);
        card.monitor = monitor;
    }
    visibility() {
        const hidden = !this.extension.state || Main.overview.visible || Main.sessionMode.isLocked;
        for (const card of this.items.values()) {
            const fullscreen = card.monitor && global.display.get_monitor_in_fullscreen(card.monitor.index);
            card.actor.visible = !hidden && !fullscreen;
        }
        if (hidden) this.cancel();
        if (!Meta.is_wayland_compositor()) this.updateInput(global.get_window_actors().filter(a => a.meta_window.get_window_type() !== Meta.WindowType.DESKTOP && !a.meta_window.customJS_ding?._keepAtBottom));
    }
    restack() {
        const windows = global.get_window_actors().filter(a => a.get_parent() === global.window_group && a.meta_window.get_window_type() !== Meta.WindowType.DESKTOP && !a.meta_window.customJS_ding?._keepAtBottom);
        const children = global.window_group.get_children();
        const firstNormal = children.find(child => windows.includes(child));
        // Only change the order when necessary. Never raise the desktop layer
        // over an application, including while a window is being restored.
        if (firstNormal) {
            if (children.indexOf(this.layer) !== children.indexOf(firstNormal) - 1)
                global.window_group.set_child_below_sibling(this.layer, firstNormal);
        } else if (children.at(-1) !== this.layer) {
            global.window_group.set_child_above_sibling(this.layer, null);
        }
        this.layer.set_size(global.stage.width, global.stage.height);
        if (!Meta.is_wayland_compositor()) this.updateInput(windows);
    }
    updateInput(windows) {
        // X11's overlay input shape must exclude normal windows covering a card.
        // Tracking a whole below-window actor would otherwise steal their clicks.
        for (const island of this.inputIslands) { Main.layoutManager.untrackChrome(island); island.destroy(); }
        this.inputIslands = [];
        for (const actor of windows) {
            const window = actor.meta_window;
            if (!this.windowSignals.has(window)) {
                const ids = ['position-changed', 'size-changed', 'notify::minimized'].map(signal => window.connect(signal, () => this.restack()));
                ids.push(window.connect('unmanaged', () => {
                    for (const id of this.windowSignals.get(window) ?? []) window.disconnect(id);
                    this.windowSignals.delete(window);
                    this.extension.defer(() => this.restack());
                }));
                this.windowSignals.set(window, ids);
            }
        }
        const covers = windows.filter(a => a.meta_window.showing_on_its_workspace() && a.meta_window.located_on_workspace(global.workspace_manager.get_active_workspace()) && !a.meta_window.minimized).map(a => a.meta_window.get_frame_rect());
        for (const card of this.items.values()) {
            if (!card.actor.visible) continue;
            let pieces = [{x:card.actor.x,y:card.actor.y,width:card.actor.width,height:card.actor.height}];
            for (const cover of covers) {
                pieces = pieces.flatMap(rect => {
                    const left=Math.max(rect.x,cover.x), top=Math.max(rect.y,cover.y);
                    const right=Math.min(rect.x+rect.width,cover.x+cover.width), bottom=Math.min(rect.y+rect.height,cover.y+cover.height);
                    if (left>=right || top>=bottom) return [rect];
                    return [{x:rect.x,y:rect.y,width:rect.width,height:top-rect.y},
                        {x:rect.x,y:bottom,width:rect.width,height:rect.y+rect.height-bottom},
                        {x:rect.x,y:top,width:left-rect.x,height:bottom-top},
                        {x:right,y:top,width:rect.x+rect.width-right,height:bottom-top}].filter(p=>p.width>0&&p.height>0);
                }).slice(0,128);
            }
            for (const rect of pieces) {
                const island=new St.Widget({name:'footy-input-island', reactive:false});
                this.layer.add_child(island);
                island.set_position(rect.x,rect.y); island.set_size(rect.width,rect.height);
                Main.layoutManager.trackChrome(island,{affectsInputRegion:true,affectsStruts:false,trackFullscreen:false});
                this.inputIslands.push(island);
            }
        }
    }
    cancel() {
        this.drag = null;
        for (const guide of this.guides) guide.hide();
    }
    positionMenu(card) {
        this.contextMenu(card, true);
    }
    contextMenu(card, positioning = false) {
        if (this.menu) this.menu.destroy();
        this.menu = new PopupMenu.PopupMenu(card.actor, .5, St.Side.TOP);
        Main.uiGroup.add_child(this.menu.actor);
        Main.panel.menuManager.addMenu(this.menu);
        this.menu.addAction('Open match', () => { if (card.match) this.extension.command('open', {fixture_id: card.match.id}); });
        const colour = new PopupMenu.PopupSubMenuMenuItem('Color');
        const editors = {};
        for (const [key, title, value] of [['color','Background',card.item.color], ['border_color','Border',card.item.border_color], ['text_color','Text / icons (blank = auto)',card.item.text_color ?? '']]) {
            const row = new PopupMenu.PopupBaseMenuItem({reactive: false});
            row.add_child(new St.Label({text: title}));
            const entry = new St.Entry({text: value, can_focus: true, hint_text: '#RRGGBB'});
            row.add_child(entry); editors[key] = entry;
            colour.menu.addMenuItem(row);
        }
        card.colorEditors = editors;
        const feedback = new PopupMenu.PopupBaseMenuItem({reactive: false});
        const error = new St.Label({text: ''}); feedback.add_child(error); colour.menu.addMenuItem(feedback);
        const apply = new St.Button({label: 'Apply colors', can_focus: true});
        apply.connect('clicked', () => {
            const values = Object.fromEntries(Object.entries(editors).map(([key, entry]) => [key, entry.get_text().trim()]));
            if (Object.entries(values).some(([key,value]) => !(key === 'text_color' && value === '') && !/^#[0-9a-fA-F]{6}$/.test(value))) { error.text = 'Use #RRGGBB'; return; }
            if (!values.text_color) values.text_color = null;
            this.extension.command('update_widget', {id: card.item.id, values}); this.menu.close();
        });
        card.applyColors = apply;
        const action = new PopupMenu.PopupBaseMenuItem({reactive: false}); action.add_child(apply); colour.menu.addMenuItem(action);
        this.menu.addMenuItem(colour);
        this.menu.addAction('Background image…', () => this.extension.command('open_widgets'));
        if (this.extension.state?.edit_mode) {
            const positions = new PopupMenu.PopupSubMenuMenuItem('Position');
            for (let row = 0; row < 4; row++) for (let col = 0; col < 5; col++)
                positions.menu.addAction(`Row ${row + 1}, column ${col + 1}`, () =>
                    this.extension.command('update_widget', {id: card.item.id, values: {x: col / 4, y: row / 3}})).setSensitive(available({...card.item, x: col/4, y: row/3}, this.extension.state.widgets, this.extension.monitors));
            this.menu.addMenuItem(positions);
            if (positioning) positions.menu.open();
        }
        this.menu.addAction('Duplicate card', () => this.extension.command('duplicate_widget', {id: card.item.id}));
        this.menu.addAction('Remove card', () => this.extension.command('remove_widget', {id: card.item.id}));
        this.menu.open();
    }
    destroy() {
        this.cancel();
        if (this.menu) { this.menu.destroy(); this.menu = null; }
        for (const card of this.items.values()) { if (Meta.is_wayland_compositor()) Main.layoutManager.untrackChrome(card.actor); card.actor.remove_all_transitions(); }
        for (const island of this.inputIslands) { Main.layoutManager.untrackChrome(island); island.destroy(); }
        this.inputIslands = [];
        for (const [window, ids] of this.windowSignals) for (const id of ids) window.disconnect(id);
        this.windowSignals.clear();
        for (const actor of this.retiring) { actor.remove_all_transitions(); actor.destroy(); }
        this.retiring.clear();
        this.items.clear();
        this.layer.destroy();
    }
}
