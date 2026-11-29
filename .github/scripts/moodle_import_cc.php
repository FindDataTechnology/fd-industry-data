<?php
// CI helper: convert an IMS Common Cartridge package with Moodle's own
// imscc11 converter and repack the result as a Moodle backup (.mbz), so
// admin/cli/restore_backup.php can restore it.
//
// Usage: php import_cc.php <course.imscc> <out.mbz>
// Requires Moodle installed at /tmp/moodle (MOODLE_DIR overrides).
define('CLI_SCRIPT', 1);
$moodledir = getenv('MOODLE_DIR') ?: '/tmp/moodle';
require($moodledir . '/config.php');
require_once($CFG->libdir . '/clilib.php');
require_once($CFG->dirroot . '/backup/util/includes/restore_includes.php');
require_once($CFG->dirroot . '/backup/converter/imscc11/lib.php');

[$file, $out] = array_slice($argv, 1);
if (!$file || !$out) {
    fwrite(STDERR, "usage: import_cc.php <course.imscc> <out.mbz>\n");
    exit(2);
}
// The CC converter opens sheets via the relative path 'cc/sheets/...'.
chdir($CFG->dirroot . '/backup');
$admin = get_admin();
$fp = get_file_packer('application/zip');
$tempdir = 'ccimport' . time();
$path = make_backup_temp_directory($tempdir);
if (!$fp->extract_to_pathname($file, $path)) {
    fwrite(STDERR, "extract failed\n");
    exit(1);
}
if (!imscc11_converter::detect_format($tempdir)) {
    fwrite(STDERR, "not a Common Cartridge 1.1 package\n");
    exit(1);
}
$conv = new imscc11_converter($tempdir, backup::FORMAT_IMSCC11, backup::FORMAT_MOODLE1,
    backup::INTERACTIVE_NO, backup::MODE_GENERAL, $admin->id);
$conv->convert();
$workdir = $conv->get_workdir_path();

$zip = new ZipArchive();
if ($zip->open($out, ZipArchive::CREATE | ZipArchive::OVERWRITE) !== true) {
    fwrite(STDERR, "cannot write $out\n");
    exit(1);
}
$it = new RecursiveIteratorIterator(
    new RecursiveDirectoryIterator($workdir, FilesystemIterator::SKIP_DOTS));
foreach ($it as $f) {
    if ($f->isFile()) {
        $zip->addFile($f->getPathname(), substr($f->getPathname(), strlen($workdir) + 1));
    }
}
$zip->close();
echo "converted: $out\n";
