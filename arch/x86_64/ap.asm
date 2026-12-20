bits 16
org 0x8000
    cli
    cld
    xor ax, ax
    mov ds, ax
    lgdt [gdtr]
    mov eax, 0x20
    mov cr4, eax
    mov eax, [0x8fe0]
    mov cr3, eax
    mov ecx, 0xc0000080
    rdmsr
    or eax, 0x900
    wrmsr
    mov eax, cr0
    or eax, 0x80010001
    mov cr0, eax
    jmp 8:long_mode

align 8
gdt: dq 0, 0x00af9b000000ffff, 0x00cf93000000ffff
gdtr: dw 23
      dd gdt

bits 64
long_mode:
    mov ax, 16
    mov ds, ax
    mov es, ax
    mov ss, ax
    mov rsp, [abs 0x8fe8]
    sub rsp, 32
    call [abs 0x8ff0]
    ud2
