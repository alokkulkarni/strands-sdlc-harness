//INTCALC  JOB (ACCT),'DAILY INTEREST',CLASS=A,MSGCLASS=X
//*--------------------------------------------------------------*
//* DAILY INTEREST BATCH: ACCOUNTS IN, INTEREST RECORDS OUT.     *
//* SAMPLE-LEGACY-COBOL FIXTURE (SDLC-HARNESS M12).              *
//*--------------------------------------------------------------*
//STEP01   EXEC PGM=INTCALC
//STEPLIB  DD DSN=PROD.LOADLIB,DISP=SHR
//ACCTIN   DD DSN=PROD.ACCOUNTS.DAILY,DISP=SHR
//INTOUT   DD DSN=PROD.INTEREST.DAILY(+1),
//            DISP=(NEW,CATLG,DELETE),
//            DCB=(RECFM=FB,LRECL=30,BLKSIZE=27990),
//            SPACE=(CYL,(5,5),RLSE)
//SYSOUT   DD SYSOUT=*
