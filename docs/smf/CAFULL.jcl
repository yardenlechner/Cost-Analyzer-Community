//CAFULL   JOB (ACCT),'COST ANALYZER',CLASS=A,MSGCLASS=H,
//             NOTIFY=&SYSUID
//* Use your site's JOB card and allocation parameters.
//* Input is an existing sequential SMF dump, not a log stream.
//* Change input DSN and use a new output DSN for each run.
//* All dates and systems in the input are included.
//* Selects whole types. Check required subtypes after transfer.
//* Review VBS DCB, space and SMS rules with site storage staff.
//FILTER   EXEC PGM=IFASMFDP
//SYSPRINT DD SYSOUT=*
//SMFIN    DD DSN=YOUR.SMF.DAILY,DISP=SHR
//SMFOUT   DD DSN=&SYSUID..CA.FULL.D001,
//            DISP=(NEW,CATLG,DELETE),UNIT=SYSDA,
//            SPACE=(CYL,(100,50),RLSE),
//            DCB=(RECFM=VBS,LRECL=32760,BLKSIZE=0)
//SYSIN    DD *
 INDD(SMFIN,OPTIONS(DUMP))
 OUTDD(SMFOUT,TYPE(30,70,72,89))
/*
//
