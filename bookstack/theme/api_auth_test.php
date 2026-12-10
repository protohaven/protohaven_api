<?php
function testIsAPIKeyValid() {
  putenv('PH_BOOKSTACK_API_KEY=id:secret');
  $valid_request = new class('Token id:secret') {
    private string $hdr;
    public function __construct(string $hdr) {
      $this->hdr = $hdr;
    }
    public function header($name) {
      return $this->hdr;
    }
  };
  $wrong_token_request = new class('Token wrong:secret') {
    public function header($name) {
      return 'Token wrong:secret';
    }
  };
  $custom_header_request = new class('id:secret') {
    public function header($name) {
      return 'id:secret';
    }
  };

  assert_equal(isAPIKeyValid($valid_request), true, "Valid BookStack REST token accepted");
  assert_equal(!isAPIKeyValid($wrong_token_request), true, "Wrong token rejected");
  assert_equal(!isAPIKeyValid($custom_header_request), true, "Legacy custom header rejected");
  putenv('PH_BOOKSTACK_API_KEY');
}
