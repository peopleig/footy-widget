import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import St from 'gi://St';
import Pango from 'gi://Pango';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {freshness, monitorFor, popupPosition} from './model.js';

export class Presenter {
    constructor(extension) {
        this.extension = extension;
        this.actor = null;
        this.event = null;
        this.monitorId = null;
        this.motionActors = [];
        this.openCount = 0;
        this.animating = false;
    }
    icon(name, size = 56) {
        return new St.Icon({gicon: Gio.icon_new_for_string(`${this.extension.path}/assets/${name}.svg`), icon_size: size});
    }
    accept(state) {
        const event = state.presentation?.visible;
        const blocked = this.extension.blocked() || state.settings?.spoiler || !state.tracking_enabled;
        if (!event || blocked || event.epoch !== state.epoch || event.watermark > state.event_watermark) {
            this.clear(blocked);
            return;
        }
        const motion = this.extension.motion();
        if (this.event && this.event.id === event.id && this.event.revision === event.revision) {
            if (this.lastMotion !== motion) { this.lastMotion = motion; this.illustrate(event, state); }
            return;
        }
        this.lastMotion = motion;
        if (this.exitActor) { this.exitActor.remove_all_transitions(); this.exitActor.destroy(); this.exitActor = null; }
        const correction = this.actor && this.event?.fixture_id === event.fixture_id && event.kind === 'correction';
        if (!correction) this.clear(true);
        this.event = {...event};
        if (!correction) {
            this.actor = new St.BoxLayout({style_class: 'footy-popup', reactive: true, track_hover: true,
                accessible_name: 'Football match update', width: 350});
            this.body = new St.Button({style_class: 'footy-popup-body', can_focus: true, x_expand: true});
            const row = new St.BoxLayout({style_class: 'footy-popup-content'});
            this.art = new St.Widget({width: 56, height: 56, y_align: Clutter.ActorAlign.CENTER,
                layout_manager: new Clutter.FixedLayout()});
            row.add_child(this.art);
            const text = new St.BoxLayout({vertical: true, x_expand: true, style_class: 'footy-popup-copy'});
            this.title = new St.Label({style_class: 'footy-popup-title'});
            this.fixture = new St.Label({style_class: 'footy-popup-fixture'});
            this.detail = new St.Label({style_class: 'footy-popup-detail'});
            for (const label of [this.title, this.fixture, this.detail]) {
                label.clutter_text.set_line_wrap(true);
                label.clutter_text.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR);
                label.clutter_text.set_ellipsize(Pango.EllipsizeMode.NONE);
                text.add_child(label);
            }
            row.add_child(text);
            this.body.set_child(row);
            this.body.connect('clicked', () => {
                if (!this.event?.preview) this.extension.command('open', {fixture_id: this.event.fixture_id});
                this.dismiss();
            });
            this.actor.add_child(this.body);
            const close = new St.Button({style_class: 'footy-popup-close', label: '×', accessible_name: 'Dismiss match update',
                can_focus: true, y_align: Clutter.ActorAlign.START});
            close.connect('clicked', () => this.dismiss());
            this.actor.add_child(close);
            this.actor.connect('notify::hover', () => this.hover(this.actor?.hover ?? false));
            this.actor.connect('key-focus-in', () => this.hover(true));
            this.actor.connect('key-focus-out', () => this.hover(this.actor?.hover ?? false));
            this.actor.connect('key-press-event', (actor, ev) => {
                if (ev.get_key_symbol() === Clutter.KEY_Escape && actor.contains(global.stage.key_focus)) {
                    this.dismiss(); return Clutter.EVENT_STOP;
                }
                return Clutter.EVENT_PROPAGATE;
            });
            // The tracked input region is precisely this card, never a screen-sized overlay.
            Main.layoutManager.addTopChrome(this.actor, {affectsInputRegion: true, trackFullscreen: false});
            this.openCount++;
            this.monitorId = monitorFor(state.settings.monitor, this.extension.monitors)?.id;
            this.actor.connect('notify::height', () => this.position());
            this.actor.connect('notify::width', () => this.position());
        }
        const match = state.matches.find(m => m.id === event.fixture_id);
        const score = event.score ?? {};
        this.title.text = event.preview ? 'PLACEMENT PREVIEW' : (event.title ?? 'Match update').toUpperCase();
        this.fixture.text = match ? `${state.teams[match.home].name} ${score.home ?? match.home_score ?? '—'}–${score.away ?? match.away_score ?? '—'} ${state.teams[match.away].name}` : 'Footy · synthetic preview';
        this.detail.text = event.preview ? 'Preview only · no football event' :
            `${event.minute != null ? event.minute + '′ · ' : ''}${event.player ?? event.text} · ${freshness(state)}`;
        this.actor.set_style(event.conceded ? 'border-color: #88bfe8;' : '');
        this.illustrate(event, state);
        this.position();
        if (!correction && this.extension.motion() && !event.preview && !state.policy_context?.fullscreen) {
            this.actor.opacity = 0;
            this.actor.translation_y = 12;
            this.actor.ease({opacity: 255, translation_y: 0, duration: 220, mode: Clutter.AnimationMode.EASE_OUT_QUAD});
        }
    }
    illustrate(event, state) {
        this.stopMotion();
        this.art.destroy_all_children();
        const summary = event.presentation === 'summary' || event.preview;
        let name = summary ? 'summary' : ['goal', 'yellow', 'red', 'correction', 'full_time', 'offside'].includes(event.kind) ? event.kind : event.kind === 'second_yellow' ? 'red' : 'summary';
        if (name === 'goal' && this.extension.motion()) {
            this.art.add_child(this.icon('net'));
            const ball = this.icon('ball', 20);
            ball.set_position(0, 29);
            this.art.add_child(ball);
            this.motionActors.push(ball);
            this.animating = true;
            ball.ease({translation_x: 23, rotation_angle_z: 150, duration: 1100, mode: Clutter.AnimationMode.EASE_OUT_QUAD,
                onComplete: () => {this.animating = false;}});
        } else {
            const icon = this.icon(name);
            this.art.add_child(icon);
            if (this.extension.motion() && !summary && ['yellow', 'red', 'correction', 'full_time'].includes(name)) {
                icon.translation_y = ['yellow', 'red'].includes(name) ? 7 : 0;
                icon.translation_x = name === 'correction' ? 6 : 0;
                icon.rotation_angle_z = name === 'full_time' ? -10 : 0;
                this.motionActors.push(icon);
                this.animating = true;
                icon.ease({translation_y: 0, translation_x: 0, rotation_angle_z: 0, duration: name === 'correction' ? 700 : name === 'full_time' ? 900 : 850, mode: Clutter.AnimationMode.EASE_OUT_QUAD,
                    onComplete: () => {this.animating = false;}});
            }
        }
    }
    position() {
        if (!this.actor) return;
        const monitor = this.extension.monitors.find(m => m.id === this.monitorId);
        if (!monitor) { this.clear(true); return; }
        const [x, y] = popupPosition(monitor, Math.min(this.actor.width || 350, monitor.width), this.actor.height || 104, this.extension.state.settings.corner);
        this.actor.set_position(x, y);
    }
    hover(value) { if (this.event) this.extension.command('hover_event', {id: this.event.id, value}); }
    dismiss() {
        if (this.event) this.extension.command('dismiss_event', {id: this.event.id});
        this.clear(true);
    }
    stopMotion() {
        for (const actor of this.motionActors) actor.remove_all_transitions();
        this.motionActors = [];
        this.animating = false;
    }
    clear(immediate = false) {
        this.stopMotion();
        const actor = this.actor;
        this.actor = null;
        this.event = null;
        if (!actor) return;
        actor.remove_all_transitions();
        // No invisible exit actor is left in the input region.
        Main.layoutManager.removeChrome(actor);
        if (!immediate && this.extension.motion()) {
            Main.uiGroup.add_child(actor);
            actor.reactive = false;
            actor.get_children().forEach(child => { child.reactive = false; });
            this.exitActor = actor;
            actor.ease({opacity: 0, translation_y: 6, duration: 160, mode: Clutter.AnimationMode.EASE_IN_QUAD,
                onComplete: () => {actor.destroy(); if (this.exitActor === actor) this.exitActor = null;}});
        } else actor.destroy();
    }
    destroy() {
        this.clear(true);
        if (this.exitActor) { this.exitActor.remove_all_transitions(); this.exitActor.destroy(); this.exitActor = null; }
    }
}
