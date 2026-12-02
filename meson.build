project('footy-widget', version: '0.6.0', meson_version: '>=0.63.0')
python = find_program('/usr/bin/python3')
glib_resources = find_program('glib-compile-resources')
data_root = get_option('prefix') / get_option('datadir') / 'footy-widget'
bindir = get_option('prefix') / get_option('bindir')
configuration = configuration_data()
configuration.set_quoted('DATA_ROOT', data_root)
configuration.set('BINDIR', bindir)
foreach launcher : ['footy-widget', 'footy-widget-service']
  configure_file(input: 'packaging/' + launcher + '.in', output: launcher,
    configuration: configuration, install: true, install_dir: get_option('bindir'),
    install_mode: 'rwxr-xr-x')
endforeach
configure_file(input: 'packaging/io.github.footywidget.App.desktop.in', output: 'io.github.footywidget.App.desktop',
  configuration: configuration, install: true, install_dir: get_option('datadir') / 'applications')
foreach name : ['App', 'Demo']
  configure_file(input: 'packaging/io.github.footywidget.' + name + '.service.in', output: 'io.github.footywidget.' + name + '.service',
    configuration: configuration, install: true, install_dir: get_option('datadir') / 'dbus-1' / 'services')
endforeach
resources = custom_target('footy-widget-resources', input: 'data/footy-widget.gresource.xml',
  output: 'footy-widget.gresource', command: [glib_resources, '@INPUT@', '--target=@OUTPUT@', '--sourcedir=' + meson.project_source_root()],
  depend_files: files('data/ui/app-window.ui', 'data/style.css', 'assets/Football.svg'),
  build_by_default: true, install: true, install_dir: get_option('datadir') / 'footy-widget' / 'data')
install_subdir('assets', install_dir: get_option('datadir') / 'footy-widget')
install_subdir('footy_widget', install_dir: get_option('datadir') / 'footy-widget', exclude_directories: ['__pycache__'])
install_data('data/style.css', install_dir: get_option('datadir') / 'footy-widget' / 'data')
install_subdir('data/ui', install_dir: get_option('datadir') / 'footy-widget' / 'data')
install_data('assets/Football.svg', rename: 'io.github.footywidget.App.svg', install_dir: get_option('datadir') / 'icons/hicolor/scalable/apps')
install_subdir('extension', strip_directory: true, install_dir: get_option('datadir') / 'gnome-shell/extensions/footy-widget@local')
install_data('README.md', 'SETUP.md', 'PLAN.md', 'STEPS.md', 'UI_SPEC.md', 'ISSUES.md', 'UPDATED_API.md', install_dir: get_option('datadir') / 'doc/footy-widget')
test('domain', python, args: ['-m', 'unittest', 'discover', '-s', meson.project_source_root() / 'tests', '-q'],
  env: ['PYTHONPATH=' + meson.project_source_root()])

install_data('assets/fonts/PT_Sans-Web-Regular.ttf', 'assets/fonts/PT_Sans-Web-Bold.ttf', 'assets/fonts/OFL.txt', install_dir: get_option('datadir') / 'fonts/footy-widget')
