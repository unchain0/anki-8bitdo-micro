#define _GNU_SOURCE
#include <fcntl.h>
#include <linux/input.h>
#include <linux/uinput.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <unistd.h>

static int emit_event(int fd, int type, int code, int value) {
    struct input_event event;
    memset(&event, 0, sizeof(event));
    event.type = type;
    event.code = code;
    event.value = value;
    return (int)write(fd, &event, sizeof(event));
}

static int set_abs(int fd, int code, int minimum, int maximum) {
    struct uinput_abs_setup setup;
    memset(&setup, 0, sizeof(setup));
    setup.code = code;
    setup.absinfo.minimum = minimum;
    setup.absinfo.maximum = maximum;
    return ioctl(fd, UI_ABS_SETUP, &setup);
}

int main(int argc, char **argv) {
    const char *name = argc > 1 ? argv[1] : "8BitDo Micro gamepad E2E";
    int fd = open("/dev/uinput", O_WRONLY | O_NONBLOCK);
    if (fd < 0) {
        perror("open /dev/uinput");
        return 1;
    }

    if (ioctl(fd, UI_SET_EVBIT, EV_KEY) < 0 ||
        ioctl(fd, UI_SET_EVBIT, EV_ABS) < 0) {
        perror("UI_SET_EVBIT");
        return 1;
    }
    for (int i = 0; i < 16; i++) {
        if (ioctl(fd, UI_SET_KEYBIT, BTN_GAMEPAD + i) < 0) {
            perror("UI_SET_KEYBIT");
            return 1;
        }
    }

    const int axes[] = {
        ABS_X, ABS_Y, ABS_Z, ABS_RZ, ABS_GAS, ABS_BRAKE, ABS_HAT0X, ABS_HAT0Y,
    };
    const int minimums[] = {0, 0, 0, 0, 0, 0, -1, -1};
    const int maximums[] = {255, 255, 255, 255, 255, 255, 1, 1};
    for (unsigned int i = 0; i < sizeof(axes) / sizeof(axes[0]); i++) {
        if (ioctl(fd, UI_SET_ABSBIT, axes[i]) < 0 ||
            set_abs(fd, axes[i], minimums[i], maximums[i]) < 0) {
            perror("axis setup");
            return 1;
        }
    }

    struct uinput_setup setup;
    memset(&setup, 0, sizeof(setup));
    setup.id.bustype = BUS_BLUETOOTH;
    setup.id.vendor = 0x2dc8;
    setup.id.product = 0x9020;
    setup.id.version = 0x0100;
    snprintf(setup.name, UINPUT_MAX_NAME_SIZE, "%s", name);
    if (ioctl(fd, UI_DEV_SETUP, &setup) < 0 ||
        ioctl(fd, UI_DEV_CREATE) < 0) {
        perror("UI_DEV_SETUP/CREATE");
        return 1;
    }

    usleep(150000);
    emit_event(fd, EV_ABS, ABS_X, 127);
    emit_event(fd, EV_ABS, ABS_Y, 127);
    emit_event(fd, EV_ABS, ABS_Z, 127);
    emit_event(fd, EV_ABS, ABS_RZ, 127);
    emit_event(fd, EV_ABS, ABS_GAS, 0);
    emit_event(fd, EV_ABS, ABS_BRAKE, 0);
    emit_event(fd, EV_ABS, ABS_HAT0X, 0);
    emit_event(fd, EV_ABS, ABS_HAT0Y, 0);
    emit_event(fd, EV_SYN, SYN_REPORT, 0);

    printf("READY\n");
    fflush(stdout);

    char line[128];
    while (fgets(line, sizeof(line), stdin)) {
        int code = 0;
        int value = 0;
        float hold = 0.0f;
        if (line[0] == 'q') {
            break;
        }
        if (sscanf(line, "p %d %f", &code, &hold) == 2) {
            emit_event(fd, EV_KEY, code, 1);
            emit_event(fd, EV_SYN, SYN_REPORT, 0);
            usleep((useconds_t)(hold * 1000000.0f));
            emit_event(fd, EV_KEY, code, 0);
            emit_event(fd, EV_SYN, SYN_REPORT, 0);
            printf("OK\n");
            fflush(stdout);
        } else if (sscanf(line, "d %d", &code) == 1 ||
                   sscanf(line, "u %d", &code) == 1) {
            value = line[0] == 'd' ? 1 : 0;
            emit_event(fd, EV_KEY, code, value);
            emit_event(fd, EV_SYN, SYN_REPORT, 0);
            printf("OK\n");
            fflush(stdout);
        } else if (sscanf(line, "a %d %d", &code, &value) == 2) {
            emit_event(fd, EV_ABS, code, value);
            emit_event(fd, EV_SYN, SYN_REPORT, 0);
            printf("OK\n");
            fflush(stdout);
        }
    }

    ioctl(fd, UI_DEV_DESTROY);
    close(fd);
    return 0;
}
