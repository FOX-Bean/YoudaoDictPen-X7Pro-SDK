#!/bin/perl
# X7 Pro 笔头扫描开关：对 led_control (/dev/input/event2) 做 EVIOCGRAB。
# 持有 grab 期间，CaptureFrame 收不到 KEY 134（笔头按下），因此不抓帧、不亮扫描灯、
# 不进入扫描页。关闭 fd 即恢复。由 x7_scan_off.sh 启动/停止，不要直接后台运行。
use strict;
use warnings;

$SIG{TERM} = sub { exit 0; };
$SIG{INT}  = sub { exit 0; };

my $dev = shift || "/dev/input/event2";
open(my $fh, "+<", $dev) or die "open $dev: $!\n";
my $EVIOCGRAB = 0x40044590;
my $one = pack("i", 1);
ioctl($fh, $EVIOCGRAB, $one) or die "ioctl EVIOCGRAB $dev: $!\n";
print "grabbed $dev\n";
$| = 1;
sleep 3600 while 1;
