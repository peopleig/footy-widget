/* GNOME 46: one shared data subscription; separate desktop and reaction layers. */
import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import St from 'gi://St';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import * as PanelMenu from 'resource:///org/gnome/shell/ui/panelMenu.js';
import * as PopupMenu from 'resource:///org/gnome/shell/ui/popupMenu.js';
import {Cards} from './cards.js';
import {Presenter} from './presenter.js';
import {ACTIVE, freshness, phase, score} from './model.js';

const BUS = 'io.github.footywidget.Demo';
const PATH = '/io/github/footywidget/Demo';
const XML = `<node><interface name="io.github.footywidget.Demo1">
<method name="GetSnapshot"><arg type="s" direction="out"/></method>
<method name="Command"><arg type="s" direction="in"/><arg type="s" direction="out"/></method>
<signal name="StateChanged"><arg type="s"/></signal>
</interface></node>`;
const Proxy = Gio.DBusProxy.makeProxyWrapper(XML);

export default class FootyExtension extends Extension {
    enable() {
        this.enabled = true;
        this.signals = [];
        this.sources = new Set();
        this.state = null;
        this.monitors = [];
        this.connectors = new Map();
        this.registered = false;
        this.lastContext = '';
        this.button = new PanelMenu.Button(0.0, 'Footy Widget');
        this.panel = new St.BoxLayout({style_class: 'footy-panel', y_align: Clutter.ActorAlign.CENTER});
        this.labels = {};
        for (const key of ['home', 'score', 'away', 'phase']) {
            const label = new St.Label({text: '', y_align: Clutter.ActorAlign.CENTER,
                style_class: key === 'score' ? 'footy-panel-score' : 'footy-panel-label'});
            this.panel.add_child(label);
            this.labels[key] = label;
        }
        this.labels.home.text = '⚽ Footy';
        this.button.add_child(this.panel);
        Main.panel.addToStatusArea(this.uuid, this.button, 0, 'right');
        this.button.hide();
        this.cards = new Cards(this);
        this.presenter = new Presenter(this);
        this.interfaceSettings = new Gio.Settings({schema_id: 'org.gnome.desktop.interface'});
        this.connect(this.interfaceSettings, 'changed::enable-animations', () => this.refresh());
        this.connect(Main.layoutManager, 'monitors-changed', () => this.readMonitors(true));
        this.connect(global.display, 'workareas-changed', () => this.readMonitors(false));
        this.connect(global.display, 'in-fullscreen-changed', () => this.desktopContext());
        this.connect(global.workspace_manager, 'active-workspace-changed', () => { this.cards.restack(); this.desktopContext(); });
        this.connect(global.display, 'window-created', () => this.defer(() => this.cards?.restack()));
        // Mutter can move its window actors around our desktop layer whenever a
        // window is raised, restored or closed, without creating a new window.
        this.connect(global.display, 'restacked', () => this.cards?.restack());
        this.connect(Main.overview, 'showing', () => this.desktopContext());
        this.connect(Main.overview, 'hidden', () => this.desktopContext());
        this.connect(Main.sessionMode, 'updated', () => this.desktopContext());
        this.connect(this.button.menu, 'open-state-changed', (menu, open) => { if (!open) this.renderMenu(); });
        this.readMonitors(false);
        this.renderMenu();
        this.proxy = new Proxy(Gio.DBus.session, BUS, PATH, (proxy, error) => {
            if (!this.enabled) return;
            if (error) { console.warn(`Footy: ${error.message}`); return; }
            this.proxy = proxy;
            this.proxySignal = proxy.connectSignal('StateChanged', (unused, sender, [raw]) => this.accept(raw));
            this.ownerSignal = proxy.connect('notify::g-name-owner', () => {
                this.registered = false;
                if (proxy.g_name_owner) this.register();
                else this.disconnected();
            });
            this.register();
        }, null, Gio.DBusProxyFlags.DO_NOT_AUTO_START | Gio.DBusProxyFlags.DO_NOT_LOAD_PROPERTIES);
    }
    connect(object, signal, callback) { this.signals.push([object, object.connect(signal, callback)]); }
    defer(callback) {
        const id = GLib.idle_add(GLib.PRIORITY_DEFAULT_IDLE, () => {
            this.sources.delete(id);
            if (this.enabled) callback();
            return GLib.SOURCE_REMOVE;
        });
        this.sources.add(id);
    }
    register() {
        if (!this.proxy?.g_name_owner) { this.disconnected(); return; }
        this.proxy.CommandRemote(JSON.stringify({action: 'presenter_register'}), (result, error) => {
            if (!this.enabled || error) return;
            this.registered = true;
            this.lastContext = '';
            this.accept(result[0]);
            this.desktopContext();
        });
    }
    command(action, values = {}) {
        if (!this.enabled || !this.proxy?.g_name_owner) return;
        this.proxy.CommandRemote(JSON.stringify({action, ...values}), (result, error) => {
            if (error && this.enabled) {
                console.warn(`Footy command: ${error.message}`);
                this.proxy.GetSnapshotRemote((snapshot, failure) => { if (this.enabled && !failure) this.accept(snapshot[0]); });
            }
        });
    }
    accept(raw) {
        if (!this.enabled) return;
        try {
            if (raw.length > 2000000) throw new Error('Snapshot exceeds size limit');
            const state = JSON.parse(raw);
            if (state.version !== 1 || !Array.isArray(state.matches) || state.matches.length > 500 ||
                !Array.isArray(state.widgets) || state.widgets.length > 12 || !state.teams || !state.settings)
                throw new Error('Unsupported snapshot');
            if (this.state?.epoch === state.epoch && state.revision < this.state.revision) return;
            if (this.state?.epoch && state.epoch !== this.state.epoch) this.presenter.clear(true);
            this.state = state;
            this.refresh();
        } catch (error) { console.warn(`Footy snapshot: ${error.message}`); this.disconnected(); }
    }
    refresh() {
        if (!this.state) return;
        this.renderPanel();
        this.renderMenu();
        this.cards.accept(this.state);
        if (this.registered) this.presenter.accept(this.state);
    }
    disconnected() {
        this.state = null;
        this.registered = false;
        this.button.hide();
        this.presenter.clear(true);
        this.cards.cancel();
        for (const card of this.cards.items.values()) card.actor.hide();
        for (const label of Object.values(this.labels)) label.text = '';
        this.labels.home.text = '⚽ Footy';
        this.renderMenu();
    }
    motion() {
        return this.state?.animations !== false && this.state?.settings?.motion === 'system' &&
            this.interfaceSettings.get_boolean('enable-animations');
    }
    blocked() {
        return Main.sessionMode.isLocked || Main.overview.visible ||
            (this.monitors.some(m => global.display.get_monitor_in_fullscreen(m.index)) && this.state?.settings?.fullscreen !== 'summary');
    }
    readMonitors(changed) {
        if (!this.enabled) return;
        if (changed) { this.presenter.dismiss(); this.cards.cancel(); }
        this.monitors = Main.layoutManager.monitors.map((monitor, index) => {
            const work = Main.layoutManager.getWorkAreaForMonitor(index);
            return {x: work.x, y: work.y, width: work.width, height: work.height, index,
                id: this.connectors.get(`${monitor.x},${monitor.y}`) ?? `display-${index}`,
                primary: index === Main.layoutManager.primaryIndex};
        });
        this.refresh();
        this.desktopContext();
        // DisplayConfig's connector IDs survive monitor-order and resolution changes.
        Gio.DBus.session.call('org.gnome.Mutter.DisplayConfig', '/org/gnome/Mutter/DisplayConfig',
            'org.gnome.Mutter.DisplayConfig', 'GetCurrentState', null, null,
            Gio.DBusCallFlags.NO_AUTO_START, 1500, null, (connection, result) => {
                if (!this.enabled) return;
                try {
                    const [, , logical] = connection.call_finish(result).deep_unpack();
                    for (const [x, y, , , , specs] of logical) this.connectors.set(`${x},${y}`, specs[0][0]);
                    this.monitors = this.monitors.map(m => ({...m, id: this.connectors.get(`${Main.layoutManager.monitors[m.index].x},${Main.layoutManager.monitors[m.index].y}`) ?? m.id}));
                    this.refresh();
                    this.desktopContext();
                } catch (error) { /* Keep a visible, clamped primary fallback. */ }
            });
    }
    desktopContext() {
        if (!this.enabled) return;
        const values = {locked: Main.sessionMode.isLocked, overview: Main.overview.visible,
            fullscreen: this.monitors.some(m => global.display.get_monitor_in_fullscreen(m.index))};
        if (values.locked || values.overview || (values.fullscreen && this.state?.settings?.fullscreen !== 'summary')) this.presenter.clear(true);
        this.cards.visibility();
        const context = JSON.stringify({values, monitors: this.monitors});
        if (this.registered && context !== this.lastContext) {
            this.lastContext = context;
            this.command('presenter_context', {values, monitors: this.monitors});
        }
    }
    renderPanel() {
        const state = this.state;
        const match = state.matches.find(m => m.id === state.selected);
        const hidden = state.settings.spoiler;
        const age = match?.kickoff ? Date.now() - Date.parse(match.kickoff) : 0;
        this.button.visible = !!match && state.tracking_enabled && state.presentation?.enabled !== false && (state.demo !== false || (age >= -60000 && age <= 6 * 3600 * 1000));
        const next = match?.id ?? '';
        const nextScore = match && !hidden ? score(match) : '';
        const changedMatch = this.selected !== undefined && this.selected !== next;
        const changedScore = !changedMatch && this.previousScore !== undefined && this.previousScore !== nextScore;
        this.labels.home.text = match ? state.teams[match.home].short : '⚽';
        this.labels.score.text = nextScore;
        this.labels.away.text = match ? state.teams[match.away].short : 'No active match';
        this.labels.phase.text = match ? hidden ? 'Hidden' : match.minute != null ? `${match.minute}′` : match.status : '';
        if (this.motion() && changedMatch) {
            this.panel.remove_all_transitions(); this.panel.opacity = 80;
            this.panel.ease({opacity: 255, duration: 200});
        } else if (this.motion() && changedScore) {
            this.labels.score.remove_all_transitions(); this.labels.score.opacity = 90;
            this.labels.score.ease({opacity: 255, duration: 180});
        }
        this.selected = next; this.previousScore = nextScore;
        this.button.accessible_name = match && !hidden ? `${state.teams[match.home].name} ${nextScore} ${state.teams[match.away].name}. ${match.minute != null ? `${match.minute} minutes` : match.status}` : 'No active match';
    }
    renderMenu() {
        if (this.button.menu.isOpen && this.menuRows) {
            for (const [id, row] of this.menuRows) {
                const match = this.state?.matches.find(m => m.id === id);
                if (match) row.label.text = this.matchLabel(match);
            }
            if (this.menuStatus && this.state) this.menuStatus.label.text = freshness(this.state);
            return;
        }
        this.button.menu.removeAll();
        this.menuRows = new Map();
        this.menuStatus = new PopupMenu.PopupMenuItem(this.state ? freshness(this.state) : 'Service unavailable · launch ./run.sh', {reactive: false});
        this.button.menu.addMenuItem(this.menuStatus);
        if (!this.state) { this.button.menu.addAction('Reconnect', () => this.register()); return; }
        const state = this.state;
        for (const match of state.matches.filter(m => ACTIVE.has(m.status))) {
            const row = this.button.menu.addAction(this.matchLabel(match), () => this.command('open', {fixture_id: match.id}));
            this.menuRows.set(match.id, row);
            this.button.menu.addAction(`Pin ${state.teams[match.home].short}`, () => this.command('pin', {fixture_id: match.id}));
        }
        this.button.menu.addAction('Automatic priority', () => this.command('pin', {fixture_id: null}));
        this.button.menu.addAction('Open application', () => this.command('open_app'));
        this.button.menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());
        this.button.menu.addAction(state.tracking_enabled ? 'Stop tracking' : 'Resume tracking', () => this.command(state.tracking_enabled ? 'stop_tracking' : 'resume_tracking'));
        this.button.menu.addAction('Stop tracking and quit', () => this.command('stop_and_quit'));
        const background = new PopupMenu.PopupSwitchMenuItem('Track with GUI closed', state.settings.background);
        background.connect('toggled', (unused, value) => this.command('set_settings', {values: {background: value}}));
        this.button.menu.addMenuItem(background);
        this.button.menu.addAction(state.edit_mode ? 'Lock desktop layout' : 'Edit desktop layout', () => this.command('set_edit_mode', {value: !state.edit_mode}));
        this.button.menu.addAction('Undo layout change', () => this.command('undo_layout'));
        this.button.menu.addAction('Preview popup placement', () => this.command('preview_popup'));
        this.button.menu.addAction('Mute selected match', () => {
            if (state.selected) this.command('set_settings', {values: {muted_matches: [...new Set([...state.settings.muted_matches, state.selected])]}});
        });
        if (state.demo !== false) {
            for (const name of ['normal-goal', 'yellow-card', 'red-card', 'var-reversal', 'event-burst', 'full-time'])
                this.button.menu.addAction(`Replay: ${name}`, () => this.command('replay_scenario', {name}));
        } else this.button.menu.addAction('Refresh data', () => this.command('refresh'));
    }
    matchLabel(match) {
        return `${this.state.teams[match.home].short} ${this.state.settings.spoiler ? 'Hidden' : score(match)} ${this.state.teams[match.away].short} · ${phase(match)}`;
    }
    disable() {
        this.enabled = false;
        if (this.proxy?.g_name_owner && this.registered) this.proxy.CommandRemote(JSON.stringify({action: 'presenter_unregister'}), () => {});
        for (const id of this.sources) GLib.source_remove(id);
        this.sources.clear();
        for (const [object, id] of this.signals) object.disconnect(id);
        this.signals = [];
        if (this.proxySignal) this.proxy.disconnectSignal(this.proxySignal);
        if (this.ownerSignal) this.proxy.disconnect(this.ownerSignal);
        this.presenter.destroy();
        this.cards.destroy();
        this.panel.remove_all_transitions();
        for (const label of Object.values(this.labels)) label.remove_all_transitions();
        this.button.destroy();
        this.proxy = this.state = null;
        this.registered = false;
    }
}
