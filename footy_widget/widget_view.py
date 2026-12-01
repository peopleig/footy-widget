"""One monitor grid shared by identified cards, with collision-aware placement."""
from gi.repository import Gtk, Gio, GLib
from .ui import box, button, label, club_chooser
from .widgets import available, hex_color, monitor_for


class WidgetsView(Gtk.Box):
    def __init__(self, app):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        self.app, self.rows, self.updating = app, {}, False
        state = app.client.state
        clubs = sorted(state['teams'], key=lambda key: state['teams'][key]['name'])
        row = box(spacing=12)
        chooser = club_chooser([state['teams'][team]['name'] for team in clubs])
        row.append(chooser)
        def add():
            index = chooser.get_selected()
            if index < len(clubs): app.command('add_widget', team=clubs[index])
        row.append(button('Add club card', add, 'primary'))
        self.append(row)
        actions = box(spacing=12)
        self.edit = button('Edit desktop layout', lambda: app.command('set_edit_mode', value=not app.client.state['edit_mode']))
        self.undo = button('Undo layout change', lambda: app.command('undo_layout'))
        actions.append(self.edit); actions.append(self.undo)
        actions.append(button('Open previews', app.open_all_previews))
        self.append(actions)
        self.layout_box = box(True, 10, 'club-card')
        self.layout_box.append(label('Desktop layout', 'team-name'))
        self.selected_id = None
        self.card_ids = []
        self.names = None
        self.saved_colors = {}
        self.card_picker = Gtk.DropDown()
        self.card_picker.connect('notify::selected', self.select_card)
        self.layout_box.append(self.card_picker)
        self.grid = Gtk.Grid(column_spacing=6, row_spacing=6, column_homogeneous=True, row_homogeneous=True)
        self.grid_cells = {}
        for y in range(4):
            for x in range(5):
                cell = button('·', lambda col=x, row=y: self.move(col, row))
                cell.set_size_request(75, 42)
                self.grid.attach(cell, x, y, 1, 1)
                self.grid_cells[x,y] = cell
        self.layout_box.append(self.grid)
        self.layout_box.append(label('Select a card, then a free position. Occupied positions are disabled.', 'small muted', wrap=True))
        self.append(self.layout_box)
        self.list = box(True, 12)
        self.append(self.list)
        self.update(state)

    def select_card(self, widget, unused):
        if not self.updating and widget.get_selected() < len(self.card_ids):
            self.selected_id = self.card_ids[widget.get_selected()]
            self.update_grid(self.app.client.state)

    def move(self, col, row):
        if self.selected_id:
            self.change(self.selected_id, {'x':col/4, 'y':row/3})

    def add_row(self, item, state):
        ident = item['id']
        row = box(True, 10, 'club-card')
        top = box(spacing=10)
        name = label('', 'team-name'); name.set_hexpand(True); top.append(name)
        top.append(button('Preview', lambda: self.app.open_preview(next(w for w in self.app.client.state['widgets'] if w['id'] == ident))))
        top.append(button('Duplicate', lambda: self.app.command('duplicate_widget', id=ident)))
        top.append(button('Remove', lambda: self.app.command('remove_widget', id=ident)))
        row.append(top)
        controls = box(spacing=12)
        monitor_ids = ['primary'] + [m['id'] for m in state.get('monitors', []) if m['id'] != 'primary']
        monitors = Gtk.DropDown.new_from_strings(['Primary monitor']+monitor_ids[1:])
        monitors.connect('notify::selected', lambda widget, unused: self.change(ident, {'monitor':monitor_ids[widget.get_selected()]}))
        controls.append(monitors)
        position = label('', 'small muted'); controls.append(position); row.append(controls)
        colors = box(spacing=8)
        background = Gtk.Entry(placeholder_text='#000000', width_chars=9, max_width_chars=9)
        border = Gtk.Entry(placeholder_text='#ffffff', width_chars=9, max_width_chars=9)
        colors.append(label('Background', 'small')); colors.append(background)
        colors.append(label('Border', 'small')); colors.append(border)
        text_color = Gtk.Entry(placeholder_text='Auto', width_chars=9, max_width_chars=9)
        text_color.set_tooltip_text('Text and venue icon color: #RRGGBB, or leave blank for automatic')
        colors.append(label('Text / icons','small')); colors.append(text_color)
        def save():
            try:
                values = {'color':hex_color(background.get_text().strip()), 'border_color':hex_color(border.get_text().strip()), 'text_color':hex_color(text_color.get_text().strip()) if text_color.get_text().strip() else None}
            except ValueError as error:
                self.app.show_message(str(error)); return
            self.change(ident, values)
        colors.append(button('Apply colors', save))
        background.connect('activate', lambda unused:save()); border.connect('activate', lambda unused:save())
        text_color.connect('activate',lambda unused:save())
        row.append(colors)
        images=box(spacing=8)
        images.append(button('Background image…',lambda:self.choose_image(ident)))
        fit=Gtk.DropDown.new_from_strings(['Auto fit','Stretch fit','Crop fit'])
        fit.connect('notify::selected',lambda widget,unused:self.change(ident,{'image_fit':('auto','stretch','cover')[widget.get_selected()]}))
        images.append(fit)
        images.append(button('Remove image',lambda:self.app.command('set_widget_image',id=ident,path=None)))
        row.append(images)
        self.list.append(row)
        self.rows[ident] = (row, name, monitors, monitor_ids, position, background, border, fit, text_color)

    def choose_image(self, ident):
        dialog=Gtk.FileDialog(title='Choose a card background')
        image_filter=Gtk.FileFilter();image_filter.set_name('Images');image_filter.add_pixbuf_formats()
        filters=Gio.ListStore.new(Gtk.FileFilter);filters.append(image_filter);dialog.set_filters(filters)
        def selected(source,result):
            try:
                file=source.open_finish(result)
                if file and file.get_path():self.app.command('set_widget_image',id=ident,path=file.get_path())
            except GLib.Error:pass
        dialog.open(self.app.window,None,selected)

    def change(self, ident, values):
        if not self.updating: self.app.command('update_widget', id=ident, values=values)

    def update_grid(self, state):
        selected = next((w for w in state['widgets'] if w['id'] == self.selected_id), None)
        for (x,y), cell in self.grid_cells.items():
            # Display identifiers at their anchors; collisions account for actual
            # card rectangles also reserve neighbouring cells.
            occupants = [w for w in state['widgets'] if selected and monitor_for(w,state.get('monitors',[]))['id'] == monitor_for(selected,state.get('monitors',[]))['id'] and round(w['x']*4) == x and round(w['y']*3) == y]
            cell.set_label(' / '.join('#'+str(w['number']) for w in occupants) or '·')
            free = bool(selected) and available({**selected,'x':x/4,'y':y/3}, state['widgets'], state.get('monitors', []))
            cell.set_sensitive(state['edit_mode'] and free)
            cell.set_tooltip_text('Free position' if free else 'Occupied or overlaps another card')
            (cell.add_css_class if selected and round(selected['x']*4)==x and round(selected['y']*3)==y else cell.remove_css_class)('primary')

    def update(self, state):
        self.updating = True
        active = {w['id'] for w in state['widgets']}
        for ident in list(self.rows):
            if ident not in active: self.list.remove(self.rows.pop(ident)[0])
        self.card_ids = [w['id'] for w in state['widgets']]
        if self.selected_id not in active: self.selected_id = self.card_ids[0] if self.card_ids else None
        names = [f"#{w['number']} · {state['teams'][w['team']]['name']}" for w in state['widgets']]
        if names != self.names:
            self.names=names;self.card_picker.set_model(Gtk.StringList.new(names))
        if self.selected_id and self.card_picker.get_selected()!=self.card_ids.index(self.selected_id): self.card_picker.set_selected(self.card_ids.index(self.selected_id))
        for item in state['widgets']:
            if item['id'] not in self.rows: self.add_row(item, state)
            row, name, monitors, ids, position, background, border, fit, text_color = self.rows[item['id']]
            name.set_text(f"#{item['number']} · {state['teams'][item['team']]['name']}")
            fit.set_selected(('auto','stretch','cover').index(item['image_fit']))
            monitors.set_sensitive(state['edit_mode'])
            monitors.set_selected(ids.index(item['monitor']) if item['monitor'] in ids else 0)
            position.set_text(f"Row {round(item['y']*3)+1}, column {round(item['x']*4)+1}")
            colors=(item['color'],item['border_color'],item.get('text_color'))
            if colors != self.saved_colors.get(item['id']):
                if not background.has_focus(): background.set_text(item['color'])
                if not border.has_focus(): border.set_text(item['border_color'])
                if not text_color.has_focus():text_color.set_text(item.get('text_color') or '')
                self.saved_colors[item['id']]=colors
        self.layout_box.set_visible(state['edit_mode'])
        self.update_grid(state)
        self.edit.set_label('Lock desktop layout' if state['edit_mode'] else 'Edit desktop layout')
        self.undo.set_sensitive(state.get('layout_undo_available',False))
        self.updating = False
