OUTPUT_FORMAT(elf64-littleaarch64)
OUTPUT_ARCH(aarch64)
ENTRY(main)

PHDRS
{
  text PT_LOAD FLAGS(5);
  rodata PT_LOAD FLAGS(4);
  data PT_LOAD FLAGS(6);
  bss PT_LOAD FLAGS(6);
  dynamic PT_DYNAMIC;
}

SECTIONS
{
  . = 0;

  .text : ALIGN(0x1000) {
    HIDDEN(__text_start = .);
    KEEP(*(.nro_header))
    KEEP(*(.text.jmp))

    . = 0x80;

    *(.text .text.*)
    *(.plt .plt.*)
    HIDDEN(__text_end = .);
  } :text

  . = ALIGN(0x1000);
  .module_name : { KEEP(*(.rodata.module_name)) } :rodata

  .rodata : {
    KEEP(*(.rodata.mod0))
    *(.rodata .rodata.*)
  } :rodata

  .hash : { *(.hash) } :rodata
  .gnu.hash : { *(.gnu.hash) } :rodata
  .dynsym : { *(.dynsym .dynsym.*) } :rodata
  .dynstr : { *(.dynstr .dynstr.*) } :rodata
  .rela.dyn : { *(.rela.dyn .rela.plt) } :rodata

  .eh_frame : ONLY_IF_RO {
    HIDDEN(__eh_frame_start = .);
    KEEP(*(.eh_frame)) *(.eh_frame.*)
    HIDDEN(__eh_frame_end = .);
  } :rodata

  .eh_frame_hdr : {
    HIDDEN(__eh_frame_hdr_start = .);
    *(.eh_frame_hdr) *(.eh_frame_entry .eh_frame_entry.*)
    HIDDEN(__eh_frame_hdr_end = .);
  } :rodata

  . = ALIGN(0x1000);

  .data : {
    *(.data .data.*)
    *(.got .got.*)
    *(.got.plt .got.plt.*)
  } :data

  .dynamic : {
    HIDDEN(__dynamic_start = .);
    *(.dynamic)
  } :data :dynamic

  . = ALIGN(0x1000);

  .bss : {
    HIDDEN(__bss_start = .);
    *(.bss .bss.*)
    *(COMMON)
    . = ALIGN(8);
    HIDDEN(__nx_module_runtime = .);
    KEEP(*(.nx_module_runtime))
    . = ALIGN(8);
    HIDDEN(__bss_end = .);
  } :bss
}
