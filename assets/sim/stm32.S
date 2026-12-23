.syntax unified
.cpu cortex-m3
.thumb
.section .vectors,"a"
.word 0x20005000
.word reset
.text
.thumb_func
.global reset
reset:
  ldr r0,=0x40021018
  ldr r1,=0x4015
  str r1,[r0]
  ldr r0,=0x40010804
  ldr r1,=0x444444b4
  str r1,[r0]
  ldr r0,=0x40011000
  ldr r1,=0x44244444
  str r1,[r0,#4]
  movw r1,#0x2000
  str r1,[r0,#16]
  ldr r2,[r0,#12]
  ldr r3,=0x20000000
  str r2,[r3]
  ldr r0,=0x40013800
  movs r1,#69
  str r1,[r0,#8]
  movw r1,#0x2008
  str r1,[r0,#12]
  movs r1,#79
  str r1,[r0,#4]
  movs r1,#75
  str r1,[r0,#4]
  bkpt #0
  b .
