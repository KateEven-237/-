/****************重要说明**************
使用此程序需要添加

#include "stdio.h"      
#include "stdarg.h"		
#include "string.h"

这三个头文件
**********************************/

#include "sys.h"

void My_USART1(void)
{
	GPIO_InitTypeDef  GPIO_InitStrue;
	USART_InitTypeDef USART1_InitStrue;
	
	RCC_APB2PeriphClockCmd(RCC_APB2Periph_GPIOA, ENABLE);
	RCC_APB2PeriphClockCmd(RCC_APB2Periph_USART1, ENABLE);
	
	GPIO_InitStrue.GPIO_Mode=GPIO_Mode_AF_PP;
	GPIO_InitStrue.GPIO_Pin=USART1_GPIO_PIN_TX;
	GPIO_InitStrue.GPIO_Speed=GPIO_Speed_10MHz;		
	GPIO_Init(GPIOA,&GPIO_InitStrue);
	
	GPIO_InitStrue.GPIO_Mode=GPIO_Mode_IN_FLOATING;
	GPIO_InitStrue.GPIO_Pin=USART1_GPIO_PIN_RX;//PA10		
	GPIO_Init(GPIOA,&GPIO_InitStrue);
	
	USART1_InitStrue.USART_BaudRate=9600;
	USART1_InitStrue.USART_HardwareFlowControl=USART_HardwareFlowControl_None;
	USART1_InitStrue.USART_Mode=USART_Mode_Rx|USART_Mode_Tx;
	USART1_InitStrue.USART_Parity=USART_Parity_No;
	USART1_InitStrue.USART_StopBits=USART_StopBits_1;
	USART1_InitStrue.USART_WordLength=USART_WordLength_8b;
	
	USART_Init(USART1,&USART1_InitStrue);	
	
	
   	USART_ITConfig(USART1,USART_IT_RXNE,ENABLE);//接收中断
	  USART_Cmd(USART1,ENABLE);	

}

void USART_SendByte(USART_TypeDef* USARTx, uint16_t Data)
{
  /* Check the parameters */
  assert_param(IS_USART_ALL_PERIPH(USARTx));
  assert_param(IS_USART_DATA(Data)); 
    
  /* Transmit Data */
  USARTx->DR = (Data & (uint16_t)0x01FF);
  while (USART_GetFlagStatus(USARTx, USART_FLAG_TXE) == RESET);

}


__align(8) char USART1_TxBuff[256];  

void u1_printf(char* fmt,...) 
{  
	unsigned int i =0,length=0;
	
	va_list ap;
	va_start(ap,fmt);
	vsprintf(USART1_TxBuff,fmt,ap);
	va_end(ap);
	
	length=strlen((const char*)USART1_TxBuff);
	while(i<length)
	{
		USART_SendByte(USART1,USART1_TxBuff[i]);		
		i++;		
	}
	while(USART_GetFlagStatus(USART1,USART_FLAG_TC)==RESET);
	
}

/************************************

函数名：get_sys_tick

功能：获取系统当前时间戳（单位：毫秒）

参数：无

返回值：系统时间戳
************************************/
unsigned int get_sys_tick(void)
{
    return sysTickUptime; // 依赖系统时钟实现（如HAL_GetTick()）
}

/************************************

函数名：USART_rcv_ch

功能：将接收到的字符存入缓冲区，并更新接收状态

参数：ch-接收的字符；str_rcv-接收缓冲区结构体指针

返回值：无
************************************/
void USART_rcv_ch(unsigned char ch, DATA_RCV_STR *str_rcv)
{
    if (str_rcv->rcv_cnt < 256) { // 缓冲区未满时存入
        str_rcv->buff[str_rcv->rcv_cnt] = ch;
        str_rcv->rcv_cnt++;
        str_rcv->rcv_trick_ms = get_sys_tick(); // 更新最后接收时间戳
    }
}


/************************************

函数名：USARTx_RCVHandler

功能：通用USART接收中断处理函数

参数：USARTX-串口外设指针

返回值：无
************************************/
void USARTx_RCVHandler(USART_TypeDef *USARTX)
{
    unsigned char ch;

    if ((USARTX->SR & USART_FLAG_RXNE) || (USARTX->SR & USART_FLAG_ORE)) {
        ch = USARTX->DR; // 读取数据寄存器以清除标志位
        USART_ClearFlag(USARTX, USART_FLAG_RXNE);


				if (USARTX == USART1) { // 仅处理USART1的数据（）             
            USART_rcv_ch(ch, &str_485_IN_rcv); // 存入接收缓冲区
        }
    }
}

//串口中断
void USART1_IRQHandler(void)
{
   USARTx_RCVHandler(USART1); 
}
