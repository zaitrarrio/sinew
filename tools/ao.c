/* Per-vertex ambient occlusion by brute-force ray casting. Built and called by convert.py. */
#include <math.h>
void ao(const float*v,const float*n,int nv,const int*f,int nf,int rays,float maxd,float*out){
  for(int i=0;i<nv;i++){float N[3]={n[3*i],n[3*i+1],n[3*i+2]},T[3],B[3];
    float a[3]={fabsf(N[0])<.8f,fabsf(N[0])>=.8f,0};
    T[0]=a[1]*N[2]-a[2]*N[1];T[1]=a[2]*N[0]-a[0]*N[2];T[2]=a[0]*N[1]-a[1]*N[0];
    float l=1/sqrtf(T[0]*T[0]+T[1]*T[1]+T[2]*T[2]);for(int k=0;k<3;k++)T[k]*=l;
    B[0]=N[1]*T[2]-N[2]*T[1];B[1]=N[2]*T[0]-N[0]*T[2];B[2]=N[0]*T[1]-N[1]*T[0];
    float o[3];for(int k=0;k<3;k++)o[k]=v[3*i+k]+N[k]*.03f;
    float occ=0;for(int r=0;r<rays;r++){float u=(r+.5f)/rays,ph=2.399963f*r,s=sqrtf(u),c=sqrtf(1-u),d[3];
      for(int k=0;k<3;k++)d[k]=T[k]*s*cosf(ph)+B[k]*s*sinf(ph)+N[k]*c;
      float best=maxd;for(int t=0;t<nf;t++){const float*p=v+3*f[3*t],*q=v+3*f[3*t+1],*w=v+3*f[3*t+2];
        float e1[3]={q[0]-p[0],q[1]-p[1],q[2]-p[2]},e2[3]={w[0]-p[0],w[1]-p[1],w[2]-p[2]};
        float h[3]={d[1]*e2[2]-d[2]*e2[1],d[2]*e2[0]-d[0]*e2[2],d[0]*e2[1]-d[1]*e2[0]};
        float det=e1[0]*h[0]+e1[1]*h[1]+e1[2]*h[2];if(fabsf(det)<1e-9f)continue;float id=1/det;
        float s0[3]={o[0]-p[0],o[1]-p[1],o[2]-p[2]};float uu=id*(s0[0]*h[0]+s0[1]*h[1]+s0[2]*h[2]);if(uu<0||uu>1)continue;
        float qq[3]={s0[1]*e1[2]-s0[2]*e1[1],s0[2]*e1[0]-s0[0]*e1[2],s0[0]*e1[1]-s0[1]*e1[0]};
        float vv=id*(d[0]*qq[0]+d[1]*qq[1]+d[2]*qq[2]);if(vv<0||uu+vv>1)continue;
        float tt=id*(e2[0]*qq[0]+e2[1]*qq[1]+e2[2]*qq[2]);if(tt>1e-3f&&tt<best)best=tt;}
      occ+=1-best/maxd;}
    out[i]=1-occ/rays;}
}
