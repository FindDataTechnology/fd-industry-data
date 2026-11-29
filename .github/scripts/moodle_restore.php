<?php
// CI helper: restore a native Moodle backup into a new course (MODE_IMPORT).
// Usage: php moodle_restore.php <converted.mbz>
define('CLI_SCRIPT', 1);
$moodledir = getenv('MOODLE_DIR') ?: '/tmp/moodle';
require($moodledir . '/config.php');
require_once($CFG->libdir . '/clilib.php');
require_once($CFG->dirroot . '/backup/util/includes/restore_includes.php');

$file = $argv[1] ?? '';
if (!$file || !is_file($file)) {
    fwrite(STDERR, "usage: moodle_restore.php <converted.mbz>\n");
    exit(2);
}
$admin = get_admin();
$fp = get_file_packer('application/vnd.moodle.backup');
$tempdir = 'restore' . time();
$path = make_backup_temp_directory($tempdir);
if (!$fp->extract_to_pathname($file, $path)) {
    fwrite(STDERR, "extract failed\n");
    exit(1);
}
[$fullname, $shortname] = restore_dbops::calculate_course_names(
    0, 'Restored', 'restored');
$courseid = restore_dbops::create_new_course($fullname, $shortname, 1);

$rc = new restore_controller($tempdir, $courseid, backup::INTERACTIVE_NO,
    backup::MODE_IMPORT, $admin->id, backup::TARGET_NEW_COURSE);
$ok = $rc->execute_precheck();
echo "precheck=" . var_export($ok, true) . " status=" . $rc->get_status() . "\n";
if (!$ok) {
    print_r($rc->get_precheck_results());
    print_r($rc->get_results());
    exit(1);
}
$rc->execute_plan();
$rc->destroy();
echo "restored course id: $courseid\n";
