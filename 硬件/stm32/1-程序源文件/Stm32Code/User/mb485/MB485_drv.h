#ifndef __MB485_DRV_H_
#define __MB485_DRV_H_

#include "sys.h" // 系统级头文件，包含基础外设驱动和配置

typedef struct{

    unsigned int rcv_trick_ms;
    unsigned char buff[256];
    unsigned int rcv_cnt;
    
}DATA_RCV_STR;

unsigned short crc16tablefast(unsigned char *ptr, unsigned short len) ;
unsigned char Read_485_reg(unsigned char slav_addr, unsigned char cmd_type, unsigned short reg, unsigned short len, unsigned char *data);

extern DATA_RCV_STR  str_485_IN_rcv;       //485输入端口接收

void MB485_PIN_Init(void);
void Get_MB485_data(void);

#endif

