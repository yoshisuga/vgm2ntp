; App.Main.s - NTPPlay: pick a NinjaTracker+ song from a list and play it
;
; Lists the .ntp files in the application's folder (prefix 9:, up to 16), using
; the song name stored in each file's header. 1-9 / A-G loads the song into a
; locked handle and hands it to NinjaTrackerPlus (NTPprepare / NTPplay); any key
; stops it and goes back to the list. Esc or Q quits.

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

MAXSONGS    equ   16
NAMESIZE    equ   34                   ; per file name: length word + 32 chars
DISPSIZE    equ   32                   ; per display name: 31 chars + 0

; 40-column text rows used (row base offsets in the text page)
ROW1        equ   $080
ROW3        equ   $180
ROW5        equ   $280
ROW7        equ   $380
ROW9        equ   $0A8
ROW11       equ   $1A8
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

            sep   #$20
            ldal  BORDER
            sta   SavedBorder
            rep   #$20

            jsr   TextScreen
            ldx   #ROW1+2
            lda   #TitleStr
            jsr   Print
            ldx   #ROW3+2
            lda   #ScanStr
            jsr   Print
            jsr   ScanSongs
            jsr   ReadNames

; ------------------------------------------------------------------
; Menu: list the songs and wait for a choice
Menu
            tsc
            sta   MenuSP
            jsr   RestoreBorder
            jsr   TextScreen
            ldx   #ROW1+2
            lda   #TitleStr
            jsr   Print

            lda   SongCount
            bne   :list
            ldx   #ROW3+2
            lda   #NoSongsStr
            jsr   Print
            ldx   #ROW22+2
            lda   #KeyStr
            jsr   Print
            jsr   WaitKey
            jmp   Quit

:list
            ldx   #ROW3+2
            lda   #ChooseStr
            jsr   Print
            stz   MenuI
:row
            lda   MenuI                ; text offset of row 5 + i
            clc
            adc   #5
            asl
            tax
            lda   RowOffs,x
            sta   RowPos
            inc
            inc
            tax
            ldy   MenuI
            sep   #$20
            lda   KeyChars,y
            ora   #$80
            stal  TEXTBASE,x
            rep   #$20
            lda   RowPos
            clc
            adc   #5
            tax
            lda   MenuI
            asl
            asl
            asl
            asl
            asl
            clc
            adc   #DispNames
            jsr   Print
            inc   MenuI
            lda   MenuI
            cmp   SongCount
            bcc   :row

            ldx   #ROW22+2
            lda   #MenuKeyStr
            jsr   Print

:key
            jsr   WaitKey
            cmp   #$1B                 ; Esc
            beq   :quit
            cmp   #'Q'
            beq   :quit
            cmp   #'q'
            beq   :quit
            cmp   #'1'
            bcc   :key
            cmp   #'9'+1
            bcc   :digit
            and   #$DF                 ; letters: upper case
            cmp   #'A'
            bcc   :key
            cmp   #'G'+1
            bcs   :key
            sec
            sbc   #'A'-9
            bra   :chk
:digit      sec
            sbc   #'1'
:chk        cmp   SongCount
            bcs   :key
            sta   CurSong
            jmp   PlaySong
:quit       jmp   Quit

; WaitKey: wait for a key press, return its ASCII code (bit 7 clear) in A
WaitKey
            sep   #$20
            stal  KBDSTRB              ; forget any earlier key
            rep   #$20
:wait       ldal  KBD
            bit   #$0080
            beq   :wait
            stal  KBDSTRB
            and   #$007F
            rts

; ------------------------------------------------------------------
; PlaySong: load song CurSong, play it until a key is pressed, back to Menu
PlaySong
            stz   SongHandle
            stz   SongHandle+2
            jsr   TextScreen
            ldx   #ROW1+2
            lda   #TitleStr
            jsr   Print
            ldx   #ROW3+2
            lda   #LoadingStr
            jsr   Print
            lda   CurSong
            jsr   BuildPath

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
            PushWord #$C008            ; locked + fixed + not in special memory
                                       ; (banks $00/$01/$E0/$E1: under the Finder the
                                       ; text page can be free and the song would land
                                       ; on the screen we draw on)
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
            ldx   #ROW11+2             ; where the song sits in memory
            lda   #LoadedStr
            jsr   Print
            ldx   #ROW11+13
            lda   dpPtr+2
            jsr   PrintHex
            ldx   #ROW11+16
            lda   dpPtr
            jsr   PrintHex4
            ldx   #ROW22+2
            lda   #BackStr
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

            jsr   FreeSong
            lda   MenuSP
            tcs
            jmp   Menu

; FreeSong: dispose of the loaded song, if any
FreeSong
            lda   SongHandle
            ora   SongHandle+2
            beq   :none
            PushLong SongHandle
            _DisposeHandle
            stz   SongHandle
            stz   SongHandle+2
:none       rts

; ---- error paths: show message + code, wait for a key, back to the list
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
            lda   #BackStr
            jsr   Print
            sep   #$20
            ldal  BORDER               ; red border (the high bits are the clock's)
            and   #$F0
            ora   #$01
            stal  BORDER
            rep   #$20
            jsr   WaitKey
            jsr   FreeSong
            lda   MenuSP
            tcs
            jmp   Menu

Quit
            jsr   RestoreBorder
            _QuitGS QuitRec

; RestoreBorder: put back the border colour NTPPlay started with
RestoreBorder
            sep   #$20
            ldal  BORDER
            and   #$F0
            sta   BorderTmp
            lda   SavedBorder
            and   #$0F
            ora   BorderTmp
            stal  BORDER
            rep   #$20
            rts

; ------------------------------------------------------------------
; ScanSongs: collect the names of the .ntp files in 9: into FileNames
ScanSongs
            stz   SongCount
            _OpenGS DirOpenRec
            bcc   :opened
            rts
:opened
            lda   DirOpenRef
            sta   DirEntRef
            sta   DirCloseRef
:next
            lda   #1                   ; step to the next entry
            sta   DirBase
            sta   DirDisp
            lda   #DIRBUFSIZE
            sta   DirNameBuf
            _GetDirEntryGS DirEntRec
            bcs   :done
            lda   DirNameLen
            cmp   #5                   ; at least "x.ntp"
            bcc   :next
            cmp   #33
            bcs   :next
            tax
            sep   #$20
            mx    %10
            lda   DirNameChars-4,x
            cmp   #'.'
            bne   :skip
            lda   DirNameChars-3,x
            and   #$DF
            cmp   #'N'
            bne   :skip
            lda   DirNameChars-2,x
            and   #$DF
            cmp   #'T'
            bne   :skip
            lda   DirNameChars-1,x
            and   #$DF
            cmp   #'P'
            bne   :skip
            rep   #$20
            mx    %00
            lda   SongCount
            jsr   Mul34
            tay
            lda   DirNameLen
            sta   FileNames,y
            ldx   #0
            sep   #$20
            mx    %10
:cp         lda   DirNameChars,x
            sta   FileNames+2,y
            iny
            inx
            cpx   DirNameLen
            bcc   :cp
            rep   #$20
            mx    %00
            inc   SongCount
            lda   SongCount
            cmp   #MAXSONGS
            bcs   :done
            jmp   :next
:skip       rep   #$20
            mx    %00
            jmp   :next
:done
            _CloseGS DirCloseRec
            rts

; ReadNames: fill DispNames with each song's name from its NTP header
; (or its file name if the header can't be read)
ReadNames
            stz   NameI
:loop
            lda   NameI
            cmp   SongCount
            bcc   :go
            rts
:go
            jsr   BuildPath
            lda   NameI
            asl
            asl
            asl
            asl
            asl
            sta   DestOff
            _OpenGS OpenRec
            bcs   :file
            lda   OpenRef
            sta   HdrRef
            sta   CloseRef
            _ReadGS HdrRec
            php
            _CloseGS CloseRec
            plp
            bcs   :file
            lda   HdrXfer
            cmp   #11
            bcc   :file
            lda   HdrBuf+9
            and   #$00FF
            beq   :file
            cmp   #DISPSIZE
            bcc   :len1
            lda   #DISPSIZE-1
:len1       sta   CopyLen
            bra   :copy
:file                                  ; fall back to the file name
            lda   NameI
            jsr   Mul34
            tax
            lda   FileNames,x
            cmp   #DISPSIZE
            bcc   :len2
            lda   #DISPSIZE-1
:len2       sta   CopyLen
            ldy   #0
            sep   #$20
            mx    %10
:fc         lda   FileNames+2,x
            sta   HdrBuf+10,y
            inx
            iny
            cpy   CopyLen
            bcc   :fc
            rep   #$20
            mx    %00
:copy
            ldx   #0
            ldy   DestOff
            sep   #$20
            mx    %10
:ch         lda   HdrBuf+10,x
            and   #$7F
            cmp   #$20
            bcs   :ok
            lda   #' '
:ok         sta   DispNames,y
            inx
            iny
            cpx   CopyLen
            bcc   :ch
            lda   #0
            sta   DispNames,y
            rep   #$20
            mx    %00
            inc   NameI
            jmp   :loop

; BuildPath: A = song index; PathBuf = "9:" + its file name
BuildPath
            jsr   Mul34
            tax
            lda   FileNames,x
            sta   CopyLen
            clc
            adc   #2
            sta   PathLen
            ldy   #0
            sep   #$20
            mx    %10
:c          lda   FileNames+2,x
            sta   PathChars+2,y
            inx
            iny
            cpy   CopyLen
            bcc   :c
            rep   #$20
            mx    %00
            rts

; Mul34: A = A * NAMESIZE
Mul34
            sta   MulTmp
            asl
            asl
            asl
            asl
            asl
            clc
            adc   MulTmp
            adc   MulTmp
            rts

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
            cmp   #30
            bcc   :lenok
            lda   #30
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
; text page offsets of rows 0-23
RowOffs     dw    $000,$080,$100,$180,$200,$280,$300,$380
            dw    $028,$0A8,$128,$1A8,$228,$2A8,$328,$3A8
            dw    $050,$0D0,$150,$1D0,$250,$2D0,$350,$3D0

HexDigits   asc   '0123456789ABCDEF'
KeyChars    asc   '123456789ABCDEFG'

TitleStr    asc   'NTPPlay - NinjaTracker+ song player'
            dfb   0
ScanStr     asc   'Looking for songs ...'
            dfb   0
ChooseStr   asc   'Choose a song:'
            dfb   0
NoSongsStr  asc   'No .ntp files next to NTPPlay'
            dfb   0
MenuKeyStr  asc   '1-9/A-G: play   Esc: quit'
            dfb   0
LoadingStr  asc   'Loading ...'
            dfb   0
BlankStr    asc   '                    '
            dfb   0
SongStr     asc   'Song:'
            dfb   0
PlayingStr  asc   'Playing (song loops)'
            dfb   0
LoadedStr   asc   'Loaded at $../....'
            dfb   0
PosStr      asc   'Position $..  Pattern $..'
            dfb   0
KeyStr      asc   'Press any key to quit'
            dfb   0
BackStr     asc   'Press any key for the song list'
            dfb   0
ErrOpenStr  asc   'Could not open the song file'
            dfb   0
ErrReadStr  asc   'Could not read the song file'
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
            adrl  PathBuf
PathBuf
PathLen     dw    0
PathChars   asc   '9:'
            ds    32

EofRec      dw    2
EofRef      dw    0
EofVal      adrl  0

ReadRec     dw    4
ReadRef     dw    0
ReadBuf     adrl  0
ReadReq     adrl  0
ReadXfer    adrl  0

HdrRec      dw    4                    ; reads the start of a song for its name
HdrRef      dw    0
            adrl  HdrBuf
            adrl  48
HdrXfer     adrl  0
HdrBuf      ds    48

CloseRec    dw    1
CloseRef    dw    0

DirOpenRec  dw    2
DirOpenRef  dw    0
            adrl  DirPath
DirPath     strl  '9:'

DIRBUFSIZE  equ   40
DirEntRec   dw    7
DirEntRef   dw    0
            dw    0                    ; flags
DirBase     dw    1
DirDisp     dw    1
            adrl  DirNameBuf
            dw    0                    ; entry number
            dw    0                    ; file type
DirNameBuf  dw    DIRBUFSIZE
DirNameLen  dw    0
DirNameChars ds   DIRBUFSIZE-4

DirCloseRec dw    1
DirCloseRef dw    0

QuitRec     dw    2
            adrl  0
            dw    0

SongCount   dw    0
CurSong     dw    0
MenuI       dw    0
NameI       dw    0
RowPos      dw    0
DestOff     dw    0
CopyLen     dw    0
MulTmp      dw    0
MenuSP      dw    0
SavedBorder dw    0
BorderTmp   dw    0
SongHandle  adrl  0
ErrCode     dw    0
CurPattern  dw    0
CurPos      dw    0
FileNames   ds    MAXSONGS*NAMESIZE
DispNames   ds    MAXSONGS*DISPSIZE
MyDirectPage ds   2
MyUserId    ds    2
