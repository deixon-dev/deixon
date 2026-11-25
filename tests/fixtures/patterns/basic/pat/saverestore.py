"""Save/restore idioms whose error paths skip the restore."""


class Calibrator:
    def __init__(self, heater):
        self.heater = heater

    def bad_handler_returns(self, tune):
        old = self.heater.set_control(tune)
        try:
            self.heater.heat()
        except ValueError:
            return None
        self.heater.set_control(old)

    def bad_swallow(self, tune):
        old = self.heater.set_control(tune)
        try:
            self.heater.heat()
            self.heater.set_control(old)
        except ValueError:
            pass

    def bad_early_return(self, tune, flag):
        old = self.heater.set_control(tune)
        if flag:
            return False
        self.heater.run()
        self.heater.set_control(old)

    def bad_save_in_try(self, tune):
        try:
            old = self.heater.set_control(tune)
            self.heater.heat()
        except ValueError:
            return 0
        self.heater.set_control(old)

    def good_finally(self, tune):
        old = self.heater.set_control(tune)
        try:
            self.heater.heat()
        except ValueError:
            return None
        finally:
            self.heater.set_control(old)

    def good_handler_restores(self, tune):
        old = self.heater.set_control(tune)
        try:
            self.heater.heat()
        except ValueError:
            self.heater.set_control(old)
            return None
        self.heater.set_control(old)

    def good_reraise(self, tune):
        old = self.heater.set_control(tune)
        try:
            self.heater.heat()
        except ValueError:
            raise
        self.heater.set_control(old)

    def good_no_try(self, tune):
        old = self.heater.set_control(tune)
        self.heater.heat()
        self.heater.set_control(old)
