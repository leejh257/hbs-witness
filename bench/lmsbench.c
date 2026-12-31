// RFC 8554 / SP 800-208 LMS (single tree) benchmark harness. SHA-256 and SHA-256/192 only.
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <time.h>
#include <openssl/sha.h>
typedef struct {int n,p,w,ls;} ots_t; typedef struct {int m,h;} lms_t;
static ots_t OTS[9]={{0},{32,265,1,7},{32,133,2,6},{32,67,4,4},{32,34,8,0},{24,200,1,8},{24,101,2,6},{24,51,4,4},{24,26,8,0}};
static lms_t LMSP[15]={{0},{0},{0},{0},{0},{32,5},{32,10},{32,15},{32,20},{32,25},{24,5},{24,10},{24,15},{24,20},{24,25}};
static uint64_t hcount=0;
static void u32(uint8_t*b,uint32_t v){b[0]=v>>24;b[1]=v>>16;b[2]=v>>8;b[3]=v;}
static uint32_t g32(const uint8_t*b){return ((uint32_t)b[0]<<24)|((uint32_t)b[1]<<16)|((uint32_t)b[2]<<8)|b[3];}
static void H(const uint8_t*in,size_t len,uint8_t*out,int n){uint8_t d[32];SHA256(in,len,d);memcpy(out,d,n);hcount++;}
static int coef(const uint8_t*S,int i,int w){return (S[(i*w)/8]>>(8-(w*(i%(8/w))+w)))&((1<<w)-1);}
static void cksm(const uint8_t*Q,int n,int w,int ls,uint8_t*out){unsigned s=0;for(int i=0;i<n*8/w;i++)s+=(1u<<w)-1-coef(Q,i,w);s<<=ls;out[0]=s>>8;out[1]=s&255;}
static double now(){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return t.tv_sec+t.tv_nsec*1e-9;}
// chain: tmp <- H(I||q||u16 i||u8 j||tmp) for j in [from,to)
static void chain(const uint8_t*I,uint32_t q,int i,int from,int to,uint8_t*tmp,int n){uint8_t b[16+4+2+1+32];memcpy(b,I,16);u32(b+16,q);b[20]=i>>8;b[21]=i&255;for(int j=from;j<to;j++){b[22]=j;memcpy(b+23,tmp,n);H(b,23+n,tmp,n);}}
static void xpriv(const uint8_t*I,uint32_t q,int i,const uint8_t*seed,int n,uint8_t*x){uint8_t b[16+4+2+1+32];memcpy(b,I,16);u32(b+16,q);b[20]=i>>8;b[21]=i&255;b[22]=0xff;memcpy(b+23,seed,n);H(b,23+n,x,n);}
static void ots_pub(const uint8_t*I,uint32_t q,const uint8_t*seed,const ots_t*o,uint8_t*K){SHA256_CTX c;SHA256_Init(&c);uint8_t h[22];memcpy(h,I,16);u32(h+16,q);h[20]=0x80;h[21]=0x80;SHA256_Update(&c,h,22);uint8_t t[32];for(int i=0;i<o->p;i++){xpriv(I,q,i,seed,o->n,t);chain(I,q,i,0,(1<<o->w)-1,t,o->n);SHA256_Update(&c,t,o->n);}uint8_t d[32];SHA256_Final(d,&c);hcount++;memcpy(K,d,o->n);}
static void msghash(const uint8_t*I,uint32_t q,const uint8_t*C,const uint8_t*msg,size_t ml,int n,uint8_t*Q){SHA256_CTX c;SHA256_Init(&c);uint8_t h[22];memcpy(h,I,16);u32(h+16,q);h[20]=0x81;h[21]=0x81;SHA256_Update(&c,h,22);SHA256_Update(&c,C,n);SHA256_Update(&c,msg,ml);uint8_t d[32];SHA256_Final(d,&c);hcount++;memcpy(Q,d,n);}
typedef struct {int lt,ot;const lms_t*L;const ots_t*O;uint8_t I[16],seed[32];uint8_t*T;} key_t2;
static void tnode(key_t2*k,uint32_t r,uint8_t*out){} 
static void keygen(key_t2*k){int h=k->L->h,m=k->L->m;uint32_t N=1u<<h;k->T=malloc((size_t)2*N*m);uint8_t b[16+4+2+64],K[32];
 for(uint32_t q=0;q<N;q++){ots_pub(k->I,q,k->seed,k->O,K);memcpy(b,k->I,16);u32(b+16,N+q);b[20]=0x82;b[21]=0x82;memcpy(b+22,K,m);H(b,22+m,k->T+(size_t)(N+q)*m,m);}
 for(uint32_t r=N-1;r>=1;r--){memcpy(b,k->I,16);u32(b+16,r);b[20]=0x83;b[21]=0x83;memcpy(b+22,k->T+(size_t)2*r*m,m);memcpy(b+22+m,k->T+(size_t)(2*r+1)*m,m);H(b,22+2*m,k->T+(size_t)r*m,m);}}
static size_t sig_len(const lms_t*L,const ots_t*O){return 4+4+O->n+(size_t)O->p*O->n+4+(size_t)L->h*L->m;}
static void sign(key_t2*k,uint32_t q,const uint8_t*msg,size_t ml,uint8_t*sig){const ots_t*o=k->O;int n=o->n,h=k->L->h,m=k->L->m;uint8_t*s=sig;u32(s,q);s+=4;u32(s,k->ot);s+=4;
 uint8_t C[32],b[23+32];memcpy(b,k->I,16);u32(b+16,q);b[20]=0xff;b[21]=0xfd;b[22]=0xff;memcpy(b+23,k->seed,n);H(b,23+n,C,n);memcpy(s,C,n);s+=n;
 uint8_t V[34];msghash(k->I,q,C,msg,ml,n,V);cksm(V,n,o->w,o->ls,V+n);
 for(int i=0;i<o->p;i++){uint8_t t[32];xpriv(k->I,q,i,k->seed,n,t);chain(k->I,q,i,0,coef(V,i,o->w),t,n);memcpy(s,t,n);s+=n;}
 u32(s,k->lt);s+=4;uint32_t node=(1u<<h)+q;for(int i=0;i<h;i++){memcpy(s,k->T+(size_t)(node^1)*m,m);s+=m;node>>=1;}}
static int verify(const uint8_t*pub,const uint8_t*msg,size_t ml,const uint8_t*sig,size_t sl){int lt=g32(pub),ot=g32(pub+4);if(lt<5||lt>14||ot<1||ot>8)return 0;const lms_t*L=&LMSP[lt];const ots_t*o=&OTS[ot];if(L->m!=o->n)return 0;if(sl!=sig_len(L,o))return 0;
 const uint8_t*I=pub+8,*Kpub=pub+24;int n=o->n,m=L->m,h=L->h;uint32_t q=g32(sig);if(g32(sig+4)!=(uint32_t)ot)return 0;if(q>=(1u<<h))return 0;const uint8_t*C=sig+8,*y=C+n;const uint8_t*s2=y+(size_t)o->p*n;if(g32(s2)!=(uint32_t)lt)return 0;const uint8_t*path=s2+4;
 uint8_t V[34];msghash(I,q,C,msg,ml,n,V);cksm(V,n,o->w,o->ls,V+n);SHA256_CTX c;SHA256_Init(&c);uint8_t hd[22];memcpy(hd,I,16);u32(hd+16,q);hd[20]=0x80;hd[21]=0x80;SHA256_Update(&c,hd,22);
 for(int i=0;i<o->p;i++){uint8_t t[32];memcpy(t,y+(size_t)i*n,n);chain(I,q,i,coef(V,i,o->w),(1<<o->w)-1,t,n);SHA256_Update(&c,t,n);}uint8_t d[32],Kc[32];SHA256_Final(d,&c);hcount++;memcpy(Kc,d,n);
 uint32_t node=(1u<<h)+q;uint8_t b[22+64],tmp[32];memcpy(b,I,16);u32(b+16,node);b[20]=0x82;b[21]=0x82;memcpy(b+22,Kc,m);H(b,22+m,tmp,m);
 for(int i=0;i<h;i++){u32(b+16,node>>1);b[20]=0x83;b[21]=0x83;if(node&1){memcpy(b+22,path+(size_t)i*m,m);memcpy(b+22+m,tmp,m);}else{memcpy(b+22,tmp,m);memcpy(b+22+m,path+(size_t)i*m,m);}H(b,22+2*m,tmp,m);node>>=1;}
 return memcmp(tmp,Kpub,m)==0;}
static uint8_t*readf(const char*f,size_t*l){FILE*F=fopen(f,"rb");if(!F){perror(f);exit(2);}fseek(F,0,2);*l=ftell(F);rewind(F);uint8_t*b=malloc(*l+1);if(fread(b,1,*l,F)!=*l)exit(3);fclose(F);return b;}
static void writef(const char*f,const uint8_t*b,size_t l){FILE*F=fopen(f,"wb");fwrite(b,1,l,F);fclose(F);}
int main(int ac,char**av){
 if(ac>=5&&!strcmp(av[1],"verify")){size_t pl,ml,sl;uint8_t*p=readf(av[2],&pl),*m=readf(av[3],&ml),*s=readf(av[4],&sl);int ok=verify(p,m,ml,s,sl);printf("%d\n",ok);return ok?0:1;}
 if(ac>=6&&!strcmp(av[1],"bench")){key_t2 k;k.lt=atoi(av[2]);k.ot=atoi(av[3]);int nsig=atoi(av[4]),reps=atoi(av[5]);k.L=&LMSP[k.lt];k.O=&OTS[k.ot];
  for(int i=0;i<16;i++)k.I[i]=0xA0+i;for(int i=0;i<32;i++)k.seed[i]=0x11*(i%15)+3;
  double t0=now();hcount=0;keygen(&k);double tk=now()-t0;uint64_t hk=hcount;
  uint8_t pub[56];u32(pub,k.lt);u32(pub+4,k.ot);memcpy(pub+8,k.I,16);memcpy(pub+24,k.T+k.L->m,k.L->m);size_t pl=24+k.L->m;
  size_t sl=sig_len(k.L,k.O);uint8_t*sig=malloc(sl*nsig);uint8_t msg[200];
  hcount=0;t0=now();for(int j=0;j<nsig;j++){snprintf((char*)msg,200,"checkpoint\n%d\nrekor.example/log\n",j);sign(&k,(uint32_t)j,msg,strlen((char*)msg),sig+(size_t)j*sl);}double ts=(now()-t0)/nsig;double hs=(double)hcount/nsig;
  int bad=0;hcount=0;t0=now();for(int r=0;r<reps;r++)for(int j=0;j<nsig;j++){snprintf((char*)msg,200,"checkpoint\n%d\nrekor.example/log\n",j);bad+=!verify(pub,msg,strlen((char*)msg),sig+(size_t)j*sl,sl);}double tv=(now()-t0)/(nsig*reps);double hv=(double)hcount/(nsig*reps);
  printf("{\"lms\":%d,\"ots\":%d,\"n\":%d,\"w\":%d,\"h\":%d,\"sig_bytes\":%zu,\"pk_bytes\":%zu,\"keygen_s\":%.6f,\"keygen_hashes\":%llu,\"sign_ms\":%.6f,\"sign_hashes\":%.1f,\"verify_ms\":%.6f,\"verify_hashes\":%.1f,\"verify_fail\":%d}\n",k.lt,k.ot,k.O->n,k.O->w,k.L->h,sl,pl,tk,(unsigned long long)hk,ts*1e3,hs,tv*1e3,hv,bad);
  if(ac>=7){char f[256];snprintf(f,256,"%s.pub",av[6]);writef(f,pub,pl);snprintf(f,256,"%s.sig",av[6]);writef(f,sig,sl);snprintf((char*)msg,200,"checkpoint\n%d\nrekor.example/log\n",0);snprintf(f,256,"%s.msg",av[6]);writef(f,msg,strlen((char*)msg));}
  return 0;}
 fprintf(stderr,"usage\n");return 1;}
