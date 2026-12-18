#ifndef __RELAY_H__
#define __RELAY_H__

#include "sys.h"

/* 板载继电器通道实测负载（2026-12-08 点测）：
 *   CH1(PB6) = 加湿器      -> 宏 FAN1
 *   CH2(PB7) = 水泵        -> 宏 HUMI
 *   CH3(PB8) = 降温风扇    -> 宏 PUMP
 *   CH4(PB9) = 排风扇      -> 宏 FAN2
 * 宏名沿用旧工程命名，仅代表通道号；屏幕文字已按实际负载显示。
 */


#define RELAY_GPIO_CLK1  	RCC_APB2Periph_GPIOB
#define RELAY_GPIO_PORT1 	GPIOB
#define RELAY_GPIO_PIN1  	GPIO_Pin_6

#define RELAY_GPIO_CLK2  	RCC_APB2Periph_GPIOB
#define RELAY_GPIO_PORT2  GPIOB
#define RELAY_GPIO_PIN2 	GPIO_Pin_7

#define RELAY_GPIO_CLK3  	RCC_APB2Periph_GPIOB
#define RELAY_GPIO_PORT3  GPIOB
#define RELAY_GPIO_PIN3  	GPIO_Pin_8

#define RELAY_GPIO_CLK4  	RCC_APB2Periph_GPIOB
#define RELAY_GPIO_PORT4  GPIOB
#define RELAY_GPIO_PIN4  	GPIO_Pin_9

#define FAN1_ON       GPIO_SetBits(RELAY_GPIO_PORT1, RELAY_GPIO_PIN1)         
#define FAN1_OFF      GPIO_ResetBits(RELAY_GPIO_PORT1, RELAY_GPIO_PIN1)          

#define HUMI_ON       GPIO_SetBits(RELAY_GPIO_PORT2, RELAY_GPIO_PIN2)         
#define HUMI_OFF      GPIO_ResetBits(RELAY_GPIO_PORT2, RELAY_GPIO_PIN2)  

#define PUMP_ON       GPIO_SetBits(RELAY_GPIO_PORT3, RELAY_GPIO_PIN3)         
#define PUMP_OFF      GPIO_ResetBits(RELAY_GPIO_PORT3, RELAY_GPIO_PIN3)  

#define FAN2_ON       GPIO_SetBits(RELAY_GPIO_PORT4, RELAY_GPIO_PIN4)         
#define FAN2_OFF      GPIO_ResetBits(RELAY_GPIO_PORT4, RELAY_GPIO_PIN4)  

void RELAY_Init(void);

#endif

