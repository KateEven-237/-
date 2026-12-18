#include "sys.h"

void RELAY_Init(void)
{
	GPIO_InitTypeDef GPIO_InitStruct;
	RCC_APB2PeriphClockCmd(RCC_APB2Periph_GPIOB, ENABLE); 
	GPIO_InitStruct.GPIO_Pin = RELAY_GPIO_PIN1 | RELAY_GPIO_PIN2 | RELAY_GPIO_PIN3 | RELAY_GPIO_PIN4;
	GPIO_InitStruct.GPIO_Mode = GPIO_Mode_Out_PP;
	GPIO_InitStruct.GPIO_Speed = GPIO_Speed_50MHz;
	GPIO_Init(GPIOB, &GPIO_InitStruct);
	
	FAN1_OFF;
	HUMI_OFF;
	PUMP_OFF;
	FAN2_OFF;
}







