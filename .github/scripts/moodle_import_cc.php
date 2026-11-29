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
require_once($CFG->dirroot . '/backup/converter/moodle1/lib.php');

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
// Now Moodle-1 → Moodle-2, so restore_backup.php sees a native backup.
$conv2 = new moodle1_converter($tempdir, backup::FORMAT_MOODLE1, backup::FORMAT_MOODLE,
    backup::INTERACTIVE_NO, backup::MODE_GENERAL, $admin->id);
$conv2->convert();
$workdir = realpath($path);
echo "workdir: " . var_export($workdir, true) . "\n";
if (!$workdir || !is_file($workdir . '/moodle_backup.xml')) {
    fwrite(STDERR, "converted moodle_backup.xml not found in " . var_export($workdir, true) . "\n");
    exit(1);
}

$zip = new ZipArchive();
if ($zip->open($out, ZipArchive::CREATE | ZipArchive::OVERWRITE) !== true) {
    fwrite(STDERR, "cannot write $out\n");
    exit(1);
}
$it = new RecursiveIteratorIterator(
    new RecursiveDirectoryIterator($workdir, FilesystemIterator::SKIP_DOTS));
$n = 0;
foreach ($it as $f) {
    if ($f->isFile()) {
        $zip->addFile($f->getRealPath(), substr($f->getRealPath(), strlen($workdir) + 1));
        $n++;
    }
}
$ok = $zip->close();
echo "files: $n\n";
if ($n === 0) {
    echo shell_exec('find ' . escapeshellarg($workdir) . ' -maxdepth 3 | head -40') . "\n";
}
if (!$ok || !is_file($out) || filesize($out) === 0) {
    fwrite(STDERR, "failed to write $out\n");
    exit(1);
}
echo "converted: $out (" . filesize($out) . " bytes)\n";
