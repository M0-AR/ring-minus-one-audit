obj-m += surgeon_bench.o
KDIR ?= /usr/src/linux-headers-$(shell uname -r)
OBJECT_FILES_NON_STANDARD_surgeon_bench.o := y

all:
	$(MAKE) -C $(KDIR) M=$(CURDIR) modules

clean:
	$(MAKE) -C $(KDIR) M=$(CURDIR) clean
