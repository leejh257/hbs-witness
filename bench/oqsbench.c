// liboqs benchmark: stateful (LMS, XMSS) and stateless (ML-DSA, SLH-DSA) signatures.
// Prints one JSON line per algorithm: sizes, keygen time, mean sign / verify time.
// usage: oqsbench <nsign> <nverify_reps> <alg> [<alg> ...]   (alg = liboqs method name)
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <oqs/oqs.h>

static double now(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return t.tv_sec+t.tv_nsec*1e-9;}
static long stores=0;
static OQS_STATUS store_cb(uint8_t *buf,size_t len,void *ctx){(void)buf;(void)len;(void)ctx;stores++;return OQS_SUCCESS;}
static void mkmsg(uint8_t *m,size_t *ml,int j){*ml=(size_t)snprintf((char*)m,200,"checkpoint\nrekor.example/log\n%d\nAbCdEf0123456789AbCdEf0123456789AbCdEf0123=\n",j);}

static int bench_stfl(const char *alg,int nsign,int reps){
  OQS_SIG_STFL *s=OQS_SIG_STFL_new(alg); if(!s){fprintf(stderr,"skip %s\n",alg);return 1;}
  OQS_SIG_STFL_SECRET_KEY *sk=OQS_SIG_STFL_SECRET_KEY_new(alg);
  OQS_SIG_STFL_SECRET_KEY_SET_store_cb(sk,store_cb,NULL);
  uint8_t *pk=malloc(s->length_public_key);
  double t0=now(); if(OQS_SIG_STFL_keypair(s,pk,sk)!=OQS_SUCCESS){fprintf(stderr,"keygen fail %s\n",alg);return 1;} double tk=now()-t0;
  unsigned long long maxs=0; OQS_SIG_STFL_sigs_total(s,&maxs,sk);
  if((unsigned long long)nsign>maxs) nsign=(int)maxs;
  uint8_t *sig=malloc(s->length_signature*(size_t)nsign); size_t *sl=malloc(sizeof(size_t)*nsign); uint8_t m[200]; size_t ml;
  long st0=stores; t0=now();
  for(int j=0;j<nsign;j++){mkmsg(m,&ml,j); if(OQS_SIG_STFL_sign(s,sig+(size_t)j*s->length_signature,&sl[j],m,ml,sk)!=OQS_SUCCESS){fprintf(stderr,"sign fail %s %d\n",alg,j);return 1;}}
  double ts=(now()-t0)/nsign; long nstore=stores-st0;
  int bad=0; t0=now();
  for(int r=0;r<reps;r++)for(int j=0;j<nsign;j++){mkmsg(m,&ml,j); bad+=OQS_SIG_STFL_verify(s,m,ml,sig+(size_t)j*s->length_signature,sl[j],pk)!=OQS_SUCCESS;}
  double tv=(now()-t0)/((double)nsign*reps);
  mkmsg(m,&ml,0); m[0]^=1; int tamper_ok=OQS_SIG_STFL_verify(s,m,ml,sig,sl[0],pk)==OQS_SUCCESS;
  printf("{\"alg\":\"%s\",\"stateful\":1,\"sig_bytes\":%zu,\"pk_bytes\":%zu,\"max_sigs\":%llu,\"keygen_s\":%.6f,\"sign_ms\":%.6f,\"verify_ms\":%.6f,\"n\":%d,\"verify_fail\":%d,\"tamper_accepted\":%d,\"state_stores_per_sign\":%.3f}\n",
    alg,sl[0],s->length_public_key,maxs,tk,ts*1e3,tv*1e3,nsign,bad,tamper_ok,(double)nstore/nsign);
  fflush(stdout); OQS_SIG_STFL_SECRET_KEY_free(sk); OQS_SIG_STFL_free(s); free(pk); free(sig); free(sl); return 0;
}
static int bench_sig(const char *alg,int nsign,int reps){
  OQS_SIG *s=OQS_SIG_new(alg); if(!s){fprintf(stderr,"skip %s\n",alg);return 1;}
  uint8_t *pk=malloc(s->length_public_key),*sk=malloc(s->length_secret_key);
  double t0=now(); OQS_SIG_keypair(s,pk,sk); double tk=now()-t0;
  uint8_t *sig=malloc(s->length_signature*(size_t)nsign); size_t *sl=malloc(sizeof(size_t)*nsign); uint8_t m[200]; size_t ml;
  t0=now(); for(int j=0;j<nsign;j++){mkmsg(m,&ml,j); OQS_SIG_sign(s,sig+(size_t)j*s->length_signature,&sl[j],m,ml,sk);} double ts=(now()-t0)/nsign;
  int bad=0; t0=now();
  for(int r=0;r<reps;r++)for(int j=0;j<nsign;j++){mkmsg(m,&ml,j); bad+=OQS_SIG_verify(s,m,ml,sig+(size_t)j*s->length_signature,sl[j],pk)!=OQS_SUCCESS;}
  double tv=(now()-t0)/((double)nsign*reps);
  mkmsg(m,&ml,0); m[0]^=1; int tamper_ok=OQS_SIG_verify(s,m,ml,sig,sl[0],pk)==OQS_SUCCESS;
  printf("{\"alg\":\"%s\",\"stateful\":0,\"sig_bytes\":%zu,\"pk_bytes\":%zu,\"max_sigs\":0,\"keygen_s\":%.6f,\"sign_ms\":%.6f,\"verify_ms\":%.6f,\"n\":%d,\"verify_fail\":%d,\"tamper_accepted\":%d,\"state_stores_per_sign\":0}\n",
    alg,sl[0],s->length_public_key,tk,ts*1e3,tv*1e3,nsign,bad,tamper_ok);
  fflush(stdout); OQS_SIG_free(s); free(pk); free(sk); free(sig); free(sl); return 0;
}
int main(int ac,char **av){
  if(ac<4){fprintf(stderr,"usage: %s nsign reps alg...\n",av[0]);return 2;}
  OQS_init(); int nsign=atoi(av[1]),reps=atoi(av[2]);
  for(int i=3;i<ac;i++){ if(OQS_SIG_STFL_alg_is_enabled(av[i])) bench_stfl(av[i],nsign,reps); else bench_sig(av[i],nsign,reps); }
  OQS_destroy(); return 0;
}
