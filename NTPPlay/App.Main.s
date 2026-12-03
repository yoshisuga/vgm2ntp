; App.Main.s - NTPPlay: load a NinjaTracker+ song and play it
;
; Loads 9:Test.ntp (the file next to the application) into a locked handle,
; hands it to NinjaTrackerPlus (NTPprepare / NTPplay) and shows the song name
; and play position on the 40-column text screen. Any key stops and quits.

            REL
            DSK   MAINSEG

            use   Misc.Macs
            use   Util.Macs
            use   EDS.GSOS.Macs
            use   Mem.Macs

            mx    %00

NinjaTrackerPlus EXT                   ; entry jump table in the player segment

; direct page scratch (our own direct page from GS/OS)
dpPtr       equ   0                    ; long pointer to the loaded song
dpStr       equ   4                    ; long pointer to a string to print
dpInfo      equ   8                    ; long pointer to the player's songinfo

KBD         equ   $E0C000
KBDSTRB     equ   $E0C010
NEWVIDEO    equ   $E0C029
BORDER      equ   $E0C034
CLR80VID    equ   $E0C00C
TXTSET      equ   $E0C051
TXTPAGE1    equ   $E0C054
TEXTBASE    equ   $E00400

; 40-column text rows used (row base offsets in the text page)
ROW1        equ   $080
ROW3        equ   $180
ROW5        equ   $280
ROW7        equ   $380
ROW9        equ   $0A8
ROW11       equ   $1A8
ROW13       equ   $2A8
ROW22       equ   $350

Main
            phk
            plb

            bra   :start
            dfb   $AA,$BB,$CC,$DD

:start
            sta   MyUserId
            tdc
            sta   MyDirectPage

            _MTStartUp

            jsr   TextScreen

            ldx   #ROW1+2
            lda   #TitleStr
            jsr   Print
            ldx   #ROW3+2
            lda   #LoadingStr
            jsr   Print

; ---- open the song and find its size
            _OpenGS OpenRec
            bcc   :opened
            sta   ErrCode
            lda   #ErrOpenStr
            jmp   Fail
:opened
            lda   OpenRef
            sta   EofRef
            sta   ReadRef
            sta   CloseRef
            _GetEOFGS EofRec
            bcc   :gotEof
            sta   ErrCode
            lda   #ErrReadStr
            jmp   CloseFail
:gotEof

; ---- allocate a locked, fixed block for the whole file
            PushLong #0                ; result space
            PushLong EofVal            ; size
            PushWord MyUserId
            PushWord #$C000            ; locked + fixed
            PushLong #0                ; no location requirement
            _NewHandle
            bcc   :gotMem
            sta   ErrCode
            pla
            pla
            lda   #ErrMemStr
            jmp   CloseFail
:gotMem
            pla
            sta   SongHandle
            pla
            sta   SongHandle+2

            lda   SongHandle           ; dereference the handle
            sta   dpPtr
            lda   SongHandle+2
            sta   dpPtr+2
            ldy   #2
            lda   [dpPtr],y
            tax
            lda   [dpPtr]
            sta   dpPtr
            stx   dpPtr+2
            sta   ReadBuf
            stx   ReadBuf+2
            lda   EofVal
            sta   ReadReq
            lda   EofVal+2
            sta   ReadReq+2

            _ReadGS ReadRec
            bcc   :read
            sta   ErrCode
            lda   #ErrReadStr
            jmp   CloseFail
:read
            _CloseGS CloseRec

; ---- show the song name stored in the NTP header (byte 9 = length)
            ldx   #ROW3+2
            lda   #BlankStr
            jsr   Print
            jsr   ShowSongName

; ---- start the player
            ldx   dpPtr                ; X = address low word
            ldy   dpPtr+2              ; Y = address high word
            lda   #0                   ; normal 2-oscillator tracks
            jsl   NinjaTrackerPlus     ; NTPprepare
            rep   #$30                 ; player may return with 8-bit registers
            bcc   :prepared
            and   #$00FF
            sta   ErrCode
            lda   #ErrPrepStr
            jmp   Fail
:prepared
            lda   #0                   ; loop the song
            jsl   NinjaTrackerPlus+3   ; NTPplay
            rep   #$30                 ; player may return with 8-bit registers

            ldx   #ROW7+2
            lda   #PlayingStr
            jsr   Print
            ldx   #ROW22+2
            lda   #KeyStr
            jsr   Print

; ---- show position until a key is pressed
            ldx   #ROW9+2
            lda   #PosStr
            jsr   Print
            sep   #$20                 ; forget any key pressed before this point
            stal  KBDSTRB
            rep   #$20
:loop
            jsl   NinjaTrackerPlus+18  ; NTPgetsongpos: X/Y = pointer to songinfo
            rep   #$30                 ; player may return with 8-bit registers
            stx   dpInfo               ; songinfo: +2 pattern number, +4 song position
            sty   dpInfo+2
            ldy   #2
            lda   [dpInfo],y
            sta   CurPattern
            ldy   #4
            lda   [dpInfo],y
            sta   CurPos
            lda   CurPos
            ldx   #ROW9+12
            jsr   PrintHex
            ldx   #ROW9+25
            lda   CurPattern
            jsr   PrintHex
            ldal  KBD
            bit   #$0080
            beq   :loop
            stal  KBDSTRB

            jsl   NinjaTrackerPlus+6   ; NTPstop
            rep   #$30                 ; player may return with 8-bit registers

            PushLong SongHandle
            _DisposeHandle
            jmp   Quit

; ---- error paths: show message + code, wait for a key, quit
CloseFail
            pha
            _CloseGS CloseRec
            pla
Fail
            ldx   #ROW5+2
            jsr   Print
            ldx   #ROW7+2
            lda   #ErrCodeStr
            jsr   Print
            ldx   #ROW7+14
            lda   ErrCode
            jsr   PrintHex4
            ldx   #ROW22+2
            lda   #KeyStr
            jsr   Print
            sep   #$20
            lda   #$01                 ; red border
            stal  BORDER
            stal  KBDSTRB              ; forget any earlier key
            rep   #$20
:wait       ldal  KBD
            bit   #$0080
            beq   :wait
            stal  KBDSTRB
Quit
            _QuitGS QuitRec

; ------------------------------------------------------------------
; TextScreen: switch to the 40-column text page and clear it
TextScreen
            sep   #$20
            ldal  NEWVIDEO
            and   #$7F                 ; super hi-res off
            stal  NEWVIDEO
            lda   #0
            stal  CLR80VID
            stal  TXTSET
            stal  TXTPAGE1
            rep   #$20
            lda   #$A0A0               ; inverse-free spaces
            ldx   #0
:clr        stal  TEXTBASE,x
            inx
            inx
            cpx   #$400
            bcc   :clr
            rts

; Print: A = address (in this bank) of a 0-terminated string, X = text page offset
Print
            sta   dpStr
            phb
            phb
            pla
            and   #$00FF
            sta   dpStr+2
            ldy   #0
            sep   #$20
:ch         lda   [dpStr],y
            beq   :done
            ora   #$80
            stal  TEXTBASE,x
            inx
            iny
            bra   :ch
:done       rep   #$20
            rts

; PrintHex: A = byte, X = text page offset (prints 2 hex digits)
PrintHex
            pha
            lsr
            lsr
            lsr
            lsr
            jsr   :digit
            pla
:digit      and   #$000F
            tay
            sep   #$20
            lda   HexDigits,y
            ora   #$80
            stal  TEXTBASE,x
            rep   #$20
            inx
            rts

; PrintHex4: A = word, X = text page offset
PrintHex4
            pha
            xba
            and   #$00FF
            jsr   PrintHex
            pla
            and   #$00FF
            jmp   PrintHex

; ShowSongName: print the name from the NTP header on row 5
ShowSongName
            ldx   #ROW5+2
            lda   #SongStr
            jsr   Print
            ldy   #9
            lda   [dpPtr],y
            and   #$00FF
            cmp   #34
            bcc   :lenok
            lda   #34
:lenok      clc
            adc   #10
            sta   NameEnd
            ldx   #ROW5+8
            ldy   #10
            sep   #$20
:nm         cpy   NameEnd
            bcs   :done
            lda   [dpPtr],y
            ora   #$80
            stal  TEXTBASE,x
            inx
            iny
            bra   :nm
:done       rep   #$20
            rts

NameEnd     dw    0                    ; 10 + name length

; ------------------------------------------------------------------
HexDigits   asc   '0123456789ABCDEF'

TitleStr    asc   'NTPPlay - NinjaTracker+ song player'
            dfb   0
LoadingStr  asc   'Loading Test.ntp ...'
            dfb   0
BlankStr    asc   '                    '
            dfb   0
SongStr     asc   'Song:'
            dfb   0
PlayingStr  asc   'Playing (song loops)'
            dfb   0
PosStr      asc   'Position $..  Pattern $..'
            dfb   0
KeyStr      asc   'Press any key to quit'
            dfb   0
ErrOpenStr  asc   'Could not open 9:Test.ntp'
            dfb   0
ErrReadStr  asc   'Could not read Test.ntp'
            dfb   0
ErrMemStr   asc   'Not enough memory for the song'
            dfb   0
ErrPrepStr  asc   'NTPprepare rejected the file'
            dfb   0
ErrCodeStr  asc   'Error code: $'
            dfb   0

; GS/OS parameter blocks
OpenRec     dw    2
OpenRef     dw    0
            adrl  SongPath
SongPath    strl  '9:Test.ntp'

EofRec      dw    2
EofRef      dw    0
EofVal      adrl  0

ReadRec     dw    4
ReadRef     dw    0
ReadBuf     adrl  0
ReadReq     adrl  0
ReadXfer    adrl  0

CloseRec    dw    1
CloseRef    dw    0

QuitRec     dw    2
            adrl  0
            dw    0

SongHandle  adrl  0
ErrCode     dw    0
CurPattern  dw    0
CurPos      dw    0
MyDirectPage ds   2
MyUserId    ds    2
