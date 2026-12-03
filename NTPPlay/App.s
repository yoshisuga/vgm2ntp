            TYP   $B3                  ; S16 file type
            DSK   NTPPlay

            XPL

; Segment #1: main program
            ASM   App.Main.s
            SNA   Main

; Segment #2: NinjaTrackerPlus player (relocatable copy of ninjatrackerplus.s)
            ASM   NTP.Player.s
            SNA   NTPPlayer
