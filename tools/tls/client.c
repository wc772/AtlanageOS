#include <bearssl.h>
#include "roots.h"
static br_ssl_client_context sc;
static br_x509_minimal_context xc;
static unsigned char buf[BR_SSL_BUFSIZE_BIDI];
static br_x509_decoder_context dec[ROOT_COUNT];
static br_x509_trust_anchor anchors[ROOT_COUNT];
static unsigned char dn[ROOT_COUNT][512];
size_t strlen(const char *s){size_t n=0;while(s[n])n++;return n;}
int strcmp(const char *a,const char *b){while(*a && *a==*b){a++;b++;}return (unsigned char)*a-(unsigned char)*b;}
char *strcpy(char *d,const char *s){return memcpy(d,s,strlen(s)+1);}
static void append_dn(void *ctx,const void *src,size_t n){
 br_x500_name *name=ctx;
 if(n>512-name->len){name->len=512;return;}
 memcpy(name->data+name->len,src,n);name->len+=n;
}
static int entropy(unsigned long long *seed){
 unsigned a,b,c,d;
 __asm__ volatile("cpuid":"=a"(a),"=b"(b),"=c"(c),"=d"(d):"a"(1),"c"(0));
 if(!(c&(1u<<30)))return 0;
 for(int i=0;i<4;i++){
  unsigned char ok=0;
  for(int j=0;j<10 && !ok;j++)__asm__ volatile("rdrand %0; setc %1":"=&r"(seed[i]),"=qm"(ok)::"cc");
  if(!ok)return 0;
 }
 return 1;
}
unsigned tls_start(const char *host,unsigned days,unsigned seconds){
 unsigned long long seed[4];
 if(!entropy(seed))return 1;
 for(int i=0;i<ROOT_COUNT;i++){
  br_x509_trust_anchor *ta=&anchors[i];
  ta->dn.data=dn[i];ta->dn.len=0;
  br_x509_decoder_init(&dec[i],append_dn,&ta->dn);
  br_x509_decoder_push(&dec[i],roots[i],root_lengths[i]);
  br_x509_pkey *key=br_x509_decoder_get_pkey(&dec[i]);
  if(!key||!br_x509_decoder_isCA(&dec[i])||ta->dn.len>=512)return 2;
  ta->pkey=*key;ta->flags=BR_X509_TA_CA;
 }
 br_ssl_client_init_full(&sc,&xc,anchors,ROOT_COUNT);
 br_ssl_engine_set_versions(&sc.eng,BR_TLS12,BR_TLS12);
 static const uint16_t suites[]={BR_TLS_ECDHE_RSA_WITH_AES_128_GCM_SHA256,BR_TLS_ECDHE_ECDSA_WITH_AES_128_GCM_SHA256,BR_TLS_ECDHE_RSA_WITH_CHACHA20_POLY1305_SHA256,BR_TLS_ECDHE_ECDSA_WITH_CHACHA20_POLY1305_SHA256};
 br_ssl_engine_set_suites(&sc.eng,suites,4);
 br_x509_minimal_set_time(&xc,days,seconds);
 br_ssl_engine_set_buffer(&sc.eng,buf,sizeof buf,1);
 br_ssl_engine_inject_entropy(&sc.eng,seed,sizeof seed);
 memset(seed,0,sizeof seed);
 return br_ssl_client_reset(&sc,host,0)?0:3;
}
unsigned tls_state(void){return br_ssl_engine_current_state(&sc.eng);}
unsigned tls_error(void){return br_ssl_engine_last_error(&sc.eng);}
unsigned tls_move(unsigned op,unsigned char *data,unsigned n){
 size_t len=0;unsigned char *p;
 switch(op){
 case BR_SSL_SENDREC:p=br_ssl_engine_sendrec_buf(&sc.eng,&len);break;
 case BR_SSL_RECVREC:p=br_ssl_engine_recvrec_buf(&sc.eng,&len);break;
 case BR_SSL_SENDAPP:p=br_ssl_engine_sendapp_buf(&sc.eng,&len);break;
 case BR_SSL_RECVAPP:p=br_ssl_engine_recvapp_buf(&sc.eng,&len);break;
 default:return 0;}
 if(n>len)n=(unsigned)len;if(!p||!n)return 0;
 if(op==BR_SSL_SENDREC||op==BR_SSL_RECVAPP)memcpy(data,p,n);else memcpy(p,data,n);
 switch(op){
 case BR_SSL_SENDREC:br_ssl_engine_sendrec_ack(&sc.eng,n);break;
 case BR_SSL_RECVREC:br_ssl_engine_recvrec_ack(&sc.eng,n);break;
 case BR_SSL_SENDAPP:br_ssl_engine_sendapp_ack(&sc.eng,n);br_ssl_engine_flush(&sc.eng,0);break;
 case BR_SSL_RECVAPP:br_ssl_engine_recvapp_ack(&sc.eng,n);break;}
 return n;
}
